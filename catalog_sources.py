"""Read one configured row of catalog facts without changing the source."""

import asyncio
from contextlib import closing
import csv
from decimal import Decimal, InvalidOperation
import http.client
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import posixpath
import re
import sqlite3
import time
from datetime import datetime
from urllib.parse import quote, urlencode
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile


if __package__:
    from . import dyra
else:
    import dyra


class SourceNotFound(ValueError):
    """No row matched in the scope searched."""


class SourceIncomplete(ValueError):
    """The source did not provide the necessary facts."""


class SourceUnavailable(ValueError):
    """The source could not be accessed."""


class SourceBusy(SourceUnavailable):
    """The source is busy or rate limited."""


class SourceAmbiguous(ValueError):
    """More than one row matched."""


def _text(spec, key):
    value = spec.get(key)
    if not isinstance(value, str) or not value.strip():
        raise SourceIncomplete(f"Catalog source is incomplete. Set {key}.")
    return value.strip()


def _equal(value, expected):
    if isinstance(value, str) and isinstance(expected, str):
        return value.strip().casefold() == expected.strip().casefold()
    return value == expected and isinstance(value, bool) == isinstance(expected, bool)


def _number(key, value):
    if isinstance(value, str) and key != "stock":
        value = re.sub(r"^Rp\s*", "", value.strip(), flags=re.IGNORECASE)
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
            value = value.replace(".", "")
    try:
        number = Decimal(str(value))
        if number.is_finite() and number >= 0 and number == number.to_integral_value():
            return int(number)
    except (InvalidOperation, ValueError, OverflowError):
        pass
    raise SourceIncomplete(f"Catalog source has an incomplete or invalid {key}.")


def _facts(rows, match, fields):
    matched = None
    seen_columns = set()
    for row in rows:
        seen_columns.update(row)
        if all(key in row and _equal(row[key], expected) for key, expected in match.items()):
            if matched is not None:
                raise SourceAmbiguous("Catalog source match is ambiguous.")
            matched = row
    if matched is None:
        if seen_columns and match.keys() - seen_columns:
            raise SourceIncomplete("Catalog source is incomplete. Missing match columns.")
        raise SourceNotFound("Product variant not found in catalog source.")
    facts = {}
    for key, field in fields.items():
        value = matched.get(field)
        if value is None or (isinstance(value, str) and not value.strip()):
            raise SourceIncomplete("Catalog source is incomplete. Missing a requested fact.")
        facts[key] = _number(key, value) if key in {"stock", "cost", "price", "fee"} else value
    return facts


def _tabular(values):
    rows = iter(values)
    headers = [str(value).strip() if value is not None else "" for value in next(rows, [])]
    named = [header for header in headers if header]
    if len(named) != len(set(named)):
        raise SourceAmbiguous("Catalog source has ambiguous column names.")
    for values in rows:
        if any(value is not None and value != "" for value in values):
            yield {header: value for header, value in zip(headers, values) if header}


def _json_rows(data, spec):
    if isinstance(data, (str, bytes)):
        data = json.loads(data)
    if isinstance(data, dict) and ("error" in data or data.get("success") is False):
        raise SourceUnavailable("Catalog source unavailable.")
    if "rows_key" in spec:
        key = _text(spec, "rows_key")
        data = data.get(key) if isinstance(data, dict) else None
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list) and all(isinstance(row, dict) for row in data):
        return data
    raise SourceIncomplete("Catalog source has incomplete row data.")


def _markdown_cells(line):
    cells = re.split(r"(?<!\\)\|", line)
    if cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return [cell.replace(r"\|", "|").strip() for cell in cells]


def _text_rows(text, section):
    if section:
        heading = re.compile(r"^\s*#{1,6}\s+(.+?)\s*$", re.MULTILINE)
        headings = list(heading.finditer(text))
        parts = [text[header.end(): headings[index + 1].start() if index + 1 < len(headings) else len(text)]
                 for index, header in enumerate(headings) if _equal(header[1], section)]
        if len(parts) > 1:
            raise SourceAmbiguous("Catalog section is ambiguous.")
        if not parts:
            raise SourceNotFound("Catalog section not found.")
        text = parts[0]
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [line.strip() for line in block.splitlines()]
        for index, line in enumerate(lines):
            cells = _markdown_cells(line)
            if index and cells and all(re.fullmatch(r":?-+:?", value) for value in cells) and "|" in lines[index - 1]:
                grid = []
                for row in lines[index - 1:]:
                    if "|" not in row:
                        break
                    grid.append(_markdown_cells(row))
                yield from _tabular(grid[:1] + grid[2:])
        row = {}
        for line in lines:
            key, colon, value = line.partition(":")
            if colon and key.strip() and "|" not in key and not key.startswith("#"):
                row[key.strip()] = value.strip()
        if row:
            yield row


def _xlsx_rows(data, name):
    with ZipFile(BytesIO(data)) as book:
        workbook = ET.fromstring(book.read("xl/workbook.xml"))
        sheets = [item for item in workbook.findall(".//{*}sheet") if not name or item.get("name") == name]
        if not sheets:
            raise SourceNotFound("Catalog sheet not found.")
        sheet = sheets[0]
        relationship = next(value for key, value in sheet.attrib.items() if key.endswith("}id"))
        relations = ET.fromstring(book.read("xl/_rels/workbook.xml.rels"))
        target = next(item.attrib["Target"] for item in relations if item.get("Id") == relationship)
        path = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl", target))
        strings = []
        if "xl/sharedStrings.xml" in book.namelist():
            shared = ET.fromstring(book.read("xl/sharedStrings.xml"))
            strings = ["".join(node.text or "" for node in item.iterfind(".//{*}t")) for item in shared]
        grid = []
        for row in ET.fromstring(book.read(path)).findall(".//{*}sheetData/{*}row"):
            values = []
            for cell in row.findall("{*}c"):
                column = 0
                for letter in re.match(r"[A-Z]+", cell.attrib["r"])[0]:
                    column = 26 * column + ord(letter) - ord("A") + 1
                values.extend([None] * (column - len(values)))
                value = cell.findtext("{*}v")
                kind = cell.get("t")
                if kind == "s":
                    value = strings[int(value)]
                elif kind == "inlineStr":
                    value = "".join(node.text or "" for node in cell.iterfind(".//{*}t"))
                elif kind == "e":
                    value = None
                elif kind == "b":
                    value = value == "1"
                values[column - 1] = value
            grid.append(values)
        return list(_tabular(grid))


def _data_rows(data, fmt, spec):
    if fmt == "xlsx":
        return _xlsx_rows(data, spec.get("sheet"))
    text = data.decode("utf-8-sig")
    if fmt == "json":
        return _json_rows(text, spec)
    if fmt == "csv":
        return _tabular(csv.reader(StringIO(text), strict=True))
    if fmt in {"txt", "md", "markdown"}:
        return _text_rows(text, spec.get("section"))
    raise SourceIncomplete("Catalog source format is unsupported.")


def _file_rows(spec, home):
    path = home / Path(_text(spec, "path")).expanduser()
    fmt = path.suffix.lower().lstrip(".")
    if fmt in {"db", "sqlite", "sqlite3"}:
        table = '"' + _text(spec, "table").replace('"', '""') + '"'
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            try:
                for row in db.execute(f"SELECT * FROM {table}"):
                    yield dict(row)
            except sqlite3.OperationalError as error:
                code = getattr(error, "sqlite_errorcode", 0) & 0xFF
                if code in {5, 6} or "locked" in str(error):
                    raise SourceBusy("SQLite catalog source is busy.") from None
                raise SourceUnavailable("SQLite catalog source unavailable.") from None
    else:
        yield from _data_rows(path.read_bytes(), fmt, spec)


def _google_get(host, endpoint, spec):
    headers = {}
    if "token_env" in spec:
        token = os.environ.get(_text(spec, "token_env"), "")
        if not token:
            raise SourceUnavailable("Google catalog credentials unavailable.")
        headers["Authorization"] = f"Bearer {token}"
    with closing(http.client.HTTPSConnection(host, timeout=15)) as connection:
        connection.request("GET", endpoint, headers=headers)
        with closing(connection.getresponse()) as response:
            if response.status == 429:
                raise SourceBusy("Google catalog source is busy.")
            if response.status != 200:
                raise SourceUnavailable("Google catalog source unavailable.")
            return response.read()


def _google_rows(spec):
    if spec["kind"] == "sheets":
        spreadsheet = quote(_text(spec, "spreadsheet_id"), safe="")
        cells = quote(_text(spec, "range"), safe="")
        endpoint = f"/v4/spreadsheets/{spreadsheet}/values/{cells}?valueRenderOption=UNFORMATTED_VALUE"
        data = json.loads(_google_get("sheets.googleapis.com", endpoint, spec))
        return _tabular(data.get("values", []))
    endpoint = "/drive/v3/files/" + quote(_text(spec, "file_id"), safe="")
    fmt = _text(spec, "format").lower()
    if spec.get("export"):
        mime = {"csv": "text/csv", "txt": "text/plain", "xlsx": (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )}.get(fmt)
        if not mime:
            raise SourceIncomplete("Google Drive export format is unsupported.")
        endpoint += "/export?" + urlencode({"mimeType": mime})
    else:
        endpoint += "?alt=media"
    return _data_rows(_google_get("www.googleapis.com", endpoint, spec), fmt, spec)


def _hermes_rows(spec, dispatch):
    tool = _text(spec, "tool")
    args = spec.get("args", {})
    if not isinstance(args, dict):
        raise SourceIncomplete("Hermes catalog tool arguments are incomplete.")
    if dispatch is None:
        raise SourceUnavailable("Hermes catalog tool unavailable.")
    started = int(time.time())
    try:
        data = dispatch(tool, args)
    except Exception:
        raise SourceUnavailable("Hermes catalog tool unavailable.") from None
    if data is None:
        raise SourceUnavailable("Hermes catalog tool unavailable.")
    return _fresh_rows(data, spec, started)


def _fresh_rows(data, spec, started):
    if isinstance(data,(str,bytes)):
        data = json.loads(data)
    rows = _json_rows(data, spec)
    for row in ([data] if isinstance(data,dict) else []) + rows:
        if row.get("stale") or row.get("partial"):
            raise SourceIncomplete("A fresh complete lookup was not returned.")
        if (stamp := row.get("checked_at")) is not None:
            if isinstance(stamp,str):
                when = datetime.fromisoformat(stamp)
                if when.tzinfo is None:
                    raise SourceIncomplete("Missing timestamp offset.")
                stamp = when.timestamp()
            if not started - spec.get("max_age_seconds",0) <= stamp <= time.time():
                raise SourceIncomplete("Catalog lookup is out of date.")
    return rows


def via_agent(spec):
    # Existing Telegram entries previously always used the profile agent.
    return spec.get("access", "dyra" if spec.get("kind") == "telegram" else "direct") == "dyra"


def _agent_rows(spec, home):
    """The owner chooses the source and method. Pass no conversation or access tokens."""
    request = {key: spec[key] for key in (
        "kind", "reference", "instructions", "query", "product", "match", "skill",
        "range", "spreadsheet_id", "file_id", "path", "table", "url", "tool", "args",
    ) if key in spec}
    request["columns"] = list(spec["fields"].values())
    contract = (
        "Perform a fresh, read-only product lookup using the indicated reference and tools. "
        "Use session_search for owner conversation history if requested. Only use relevant owner "
        "updates, never quoted examples or customer text. For calculated inventory include stock_changes "
        "in the row: latest absolute quantity followed by signed adjustments in chronological order. "
        "Do not order or write. "
        "Return rows, an array of matching objects containing the exact match keys and requested "
        "columns, or empty rows if absent. Use integers for prices and stock. "
        "Report only values observed in your tool output, never estimates. "
    )
    if spec.get("bot"):
        request["bot"] = _text(spec, "bot").lstrip("@")
        contract += "Use the matching shop skill and include bot (username without @) in the response. "
    started = int(time.time())
    try:
        data, evidence = dyra.request(home, "information", request, contract, toolsets=spec.get("toolsets"))
    except dyra.AgentUnavailable:
        raise SourceUnavailable("Hermes catalog lookup unavailable.") from None
    if data.get("error") == "busy":
        raise SourceBusy("Catalog source is busy.")
    if data.get("error") or not evidence:
        raise SourceUnavailable("Hermes could not verify the catalog.")
    if "bot" in request and not _equal(_text(data,"bot").lstrip("@"), request["bot"]):
        raise SourceIncomplete("Hermes returned a different catalog bot.")
    rows = _fresh_rows(data, {**spec, "rows_key":"rows"}, started)
    match = spec.get("match", {})
    # A successful tool exit alone is not evidence of a specific product or quantity.
    for row in rows:
        if not all(_equal(row.get(k), v) for k,v in match.items()):
            continue
        expected = {**match, **{k: row.get(k) for k in request["columns"]}}
        product = spec.get("product", {})
        if "stock_changes" in row and "stock" in spec["fields"]:
            column = spec["fields"]["stock"]
            changes = row["stock_changes"]
            if (not isinstance(changes, list) or not changes or not all(type(n) is int for n in changes)
                    or sum(changes) != expected[column]
                    or not any(_supports_changes(output, product, changes) for output in evidence)):
                raise SourceIncomplete("Inventory updates were not supported by owner history.")
            del expected[column]
        if expected and not any(_supports_row(output, expected, product) for output in evidence):
            raise SourceIncomplete("The requested facts were not present in a lookup result.")
    return rows


def _supports_changes(output, product, changes):
    if not isinstance(output, dict):
        return False
    # Hermes session_search returns one result per conversation. Never mix sessions.
    for result in output.get("results", [output]):
        if not isinstance(result, dict):
            continue
        values = (abs(n) for n in changes)
        next_change = next(values)
        for entry in result.get("messages", ()):
            if not isinstance(entry, dict) or entry.get("role") != "user":
                continue
            text = entry.get("content", "")
            if not isinstance(text, str) or not any(_observed(v, text) for v in product.values()):
                continue
            for number in re.findall(r"(?<!\w)\d+(?!\w)", text):
                if int(number) == next_change:
                    next_change = next(values, None)
                    if next_change is None:
                        return True
    return False


def _supports_row(output, expected, product):
    """Require the facts to occur together, including in multi-item tool output."""
    if isinstance(output, str):
        try:
            parsed = json.loads(output)
        except ValueError:
            return any(all(_observed(v, line) for v in expected.values()) for line in output.splitlines())
        return _supports_row(parsed, expected, product)
    if isinstance(output, list):
        return any(_supports_row(row, expected, product) for row in output)
    if not isinstance(output, dict) or output.get("partial") or output.get("stale"):
        return False
    if output.get("role") == "user" and isinstance(output.get("content"),str):
        text = output["content"]
        return (any(_observed(v, text) for v in product.values())
                and all(_observed(v, text) for v in expected.values()))
    if expected.keys() <= output.keys():
        return (all(_equal(output[k], v) for k,v in expected.items())
                and all(_equal(output[k], v) for k,v in product.items() if k in output and k not in expected))
    return any(_supports_row(value, expected, product) for value in output.values()
               if isinstance(value, (dict,list)) or isinstance(value,str) and value.strip().startswith(("{","[")))


def _observed(value, output):
    if value is None:
        return False
    text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False) in text
    return bool(re.search(r"(?<!\w)" + re.escape(str(value)) + r"(?!\w)", text, re.I))


def _read_source(spec, home, dispatch):
    fields = spec.get("fields")
    match = spec.get("match", {})
    if (not isinstance(fields, dict) or not fields or not isinstance(match, dict)
            or not all(isinstance(field, str) and field.strip() for field in fields.values())):
        raise SourceIncomplete("Catalog source requires a fields mapping and an optional match mapping.")
    kind = spec.get("kind")
    try:
        if via_agent(spec):
            rows = _agent_rows(spec, home)
        elif kind == "file":
            rows = _file_rows(spec, home)
        elif kind in {"sheets", "drive"}:
            rows = _google_rows(spec)
        elif kind == "hermes" or spec.get("tool"):
            rows = _hermes_rows(spec, dispatch)
        else:
            raise SourceIncomplete("Catalog source kind is unsupported.")
        return _facts(rows, match, fields)
    except (SourceUnavailable, SourceIncomplete, SourceNotFound, SourceAmbiguous):
        raise
    except (OSError, http.client.HTTPException, sqlite3.Error):
        raise SourceUnavailable("Catalog source unavailable.") from None
    except (ValueError, SyntaxError, BadZipFile, ET.ParseError, csv.Error, KeyError,
            TypeError, AttributeError, IndexError, StopIteration):
        raise SourceIncomplete("Catalog source data is incomplete or unreadable.") from None


async def read_source(spec, *, home, dispatch):
    """Read the owner-configured matching row outside the event loop."""
    return await asyncio.to_thread(_read_source, spec, home, dispatch)

# Catalog source readers

A source reads one configured product or variant. Put the source's column names and required values in `match`. Put the catalog fact names and their corresponding source columns in `fields`.

```json
{
  "kind": "file",
  "path": "catalog/inventory.csv",
  "match": {"sku": "BAG-001", "variant": "Mini"},
  "fields": {"stock": "qty", "cost": "unit_cost"}
}
```

Column names use the spelling in the source. Text values are compared exactly after trimming surrounding whitespace and ignoring case. Use text values for text columns and numeric values for numeric columns. Each source must identify a single row. Omit `match` when the source already contains just one row. Telegram requires its three match fields. Stock and rupiah amounts are returned as nonnegative whole numbers. Rupiah amounts also accept strings such as `Rp 26.000`. A missing or blank fact makes the lookup incomplete. An explicit zero is returned as zero.

## Local files

Use `kind: file` and a `path`. Relative paths start at the Hermes profile directory.

| Format | Source settings |
| --- | --- |
| CSV | Use the first row for column headers. |
| JSON | Use an object or an array of row objects. Use `rows_key` when the rows sit under a named key. |
| XLSX | Use the first row for column headers. Set `sheet` to select a worksheet by name. The default is the first worksheet. Cells with formulas use their saved values. |
| SQLite | Set `table` to the existing table name. Supported extensions are `.db`, `.sqlite`, and `.sqlite3`. The reader opens the database in read-only mode. |
| Text or Markdown | Use blank lines between groups of `key: value` lines, or use a Markdown table with column headers. Set `section` to use the text under a named Markdown heading up to the next heading. |

Text files use UTF-8. CSV and JSON may start with a UTF-8 byte order mark.

## Google Sheets and Drive

For `kind: sheets`, set `spreadsheet_id` and an A1 `range`, such as `Inventory!A:D`. The first row of that range supplies column names.

For `kind: drive`, set `file_id` and `format` to `csv`, `json`, `xlsx`, `txt`, `md`, or `markdown` for an uploaded file. For a Google Workspace file, set `export: true` and use a format Google supports for that export, such as `csv` or `xlsx` for Google Sheets, or `txt` for Google Docs. The same column, sheet, section, and JSON options apply to the resulting file. Google Sheets CSV export covers the first worksheet. Use the Sheets reader and an explicit A1 range to read a different worksheet.

Set `token_env` to the name of an environment variable containing a Google OAuth bearer token with access to the configured document. The reader sends it to the fixed Google API endpoint over HTTPS and refuses redirects.

## Hermes tools

For `kind: hermes`, set `tool` to the name of a read-only supplier lookup tool available to Hermes and `args` to its fixed arguments. The tool can return a JSON object or array of row objects, including a JSON string containing that data. Set `rows_key` for a named result list.

## Telegram active catalog

For `kind: telegram`, set `bot` to the bot username served by the installed `bwr-tele-shop` skill and `query` to a fixed catalog search term. Include the seller, full product title, and variant in `match`. Use `stock` and `price` as source field names for the ready quantity and supplier price.

```json
{
  "kind": "telegram",
  "bot": "@ExampleCatalogBot",
  "query": "Travel Bag",
  "match": {"seller": "Example Store", "title": "Travel Bag", "variant": "Mini"},
  "fields": {"stock": "stock", "cost": "price"}
}
```

The reader uses the skill from the current Hermes profile and the local Telegram shop Python environment. It accepts the fixed bot declared by the skill and runs its active catalog lookup. A missing variant means it was absent from the search of the active catalog. A busy shop or a rate limit yields a busy error.

## Lookup failures

- **Not found** means there was no matching row within the search scope.
- **Incomplete** means the source did not supply enough readable data to report the requested facts.
- **Ambiguous** means multiple rows matched or a matching column or section name was duplicated.
- **Unavailable** means the source or its authorization could not be accessed. **Busy** covers a locked source, a catalog operation already in progress, or a rate limit.

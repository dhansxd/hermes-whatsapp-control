# Catalog source readers

The owner chooses a reader separately from the source. With `access: direct`, Control reads ready data. With `access: dyra`, Control asks Hermes in the same profile to check the specified reference. The customer model gets only public facts. An optional `fallback` on a direct source carries owner instructions for Dyra if the read fails. No fallback is assumed.

A source reads one configured product or variant. Put the source's column names and required values in `match`. Put the catalog fact names and their corresponding source columns in `fields`.

```json
{
  "kind": "file",
  "path": "catalog/inventory.csv",
  "match": {"sku": "BAG-001", "variant": "Mini"},
  "fields": {"stock": "qty", "cost": "unit_cost"}
}
```

Column names use the spelling in the source. Text values are compared exactly after trimming surrounding whitespace and ignoring case. Use text values for text columns and numeric values for numeric columns. Each source must identify a single row. Omit `match` when the source already contains just one row. Stock and rupiah amounts are returned as nonnegative whole numbers. Rupiah amounts also accept strings such as `Rp 26.000`. A missing or blank fact makes the lookup incomplete. An explicit zero is returned as zero.

## Owner-directed lookup

The following source can sit under any source name in `product.sources`. Give a reference that identifies the intended owner conversation, document, web page, tool or store. `fields` maps public or pricing facts to names used for this request. The profile must have access to the chosen data.

```json
{
  "access": "dyra",
  "reference": "My stock notes for the main store",
  "instructions": "Use session_search. Use my latest actual stock updates for this product. Distinguish replacement counts from additions. Ignore customer messages, quoted examples and drafts.",
  "fields": {"stock": "quantity"}
}
```

Use `primary_sources` to choose a reader per field before access. `product.topics` can map a field to words or phrases that identify a question about it. For example `{"public.lead_time":["waktu produksi","lead time"]}` can select a custom field. `public` is for customer information only. Keep credentials, internal notes, goods and cost outside it. A fixed store warranty need not come from the stock source.

For an unlisted product, configure `set_sales` with `product_ids: ["*"]` and a `lookup` object. Use the same reader options and field mapping. Direct lookup matches the requested name against `name_column` (default `name`). Set optional `pricing` and `public` overrides on the lookup. Results apply to the request and any resulting order. They do not create catalog rows. A restricted product list stays restricted.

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

## Example using an existing Telegram source

Existing `kind: telegram` entries default to `access: dyra`. For this example, set `bot` to the supplier bot served by the profile's Hermes shopping skill and `query` to a fixed catalog search term. Include the seller, full product title, and variant in `match`. Use `stock` and `price` as source field names for the ready quantity and supplier price.

```json
{
  "kind": "telegram",
  "bot": "@ExampleCatalogBot",
  "query": "Travel Bag",
  "match": {"seller": "Example Store", "title": "Travel Bag", "variant": "Mini"},
  "fields": {"stock": "stock", "cost": "price"}
}
```

When a buyer asks about a matching product, the chatbot requests a lookup before composing its answer. Control starts a one-shot `hermes chat` task in the same profile using the main agent and its model. The request contains the owner's product selectors and requested columns. The buyer's message, phone number and history stay out of the request. Manual and periodic refreshes use the same route.

Hermes uses its supplier skill to look up the item and returns the bot and matching rows as JSON. Only Hermes accesses Telegram. Control applies the account's pricing and returns public facts to the chatbot. Only the chatbot sends a WhatsApp reply. A lookup does not authorize any purchase or top-up.

This path uses the Hermes CLI's `--source tool`, `--query-file -` and `--format stream-json` support. The profile needs a working reader such as a supplier skill, a file reader or session search. The returned facts must be supported by a successful tool result. If the agent cannot complete the lookup, the result is missing or ambiguous, or the supplier is busy, check `source_status`. The affected facts remain unverified. Control has no direct Telegram fallback.

## Lookup failures

- **Not found** means there was no matching row within the search scope.
- **Incomplete** means the source did not supply enough readable data to report the requested facts.
- **Ambiguous** means multiple rows matched or a matching column or section name was duplicated.
- **Unavailable** means the source or its authorization could not be accessed. **Busy** covers a locked source, a catalog operation already in progress, or a rate limit.

# Reports and Smart Lists

Both are built on the T3 server, so they do work that would otherwise take
many requests and some local code.

## Reports

A report endpoint builds a whole collection into one CSV, XLSX or JSON file on
the server. When you want a spreadsheet, it's usually quicker than
`collect()` plus `to_csv()`. There are 83 report endpoints today:

```bash
t3api endpoints --kind report
t3api endpoints package --kind report
```

```python
client.spec.list(kind="report")
```

### Downloading

```python
import t3api_utils as t3

with t3.connect() as client:
    client.report("ITEMS_REPORT", licenses=["LIC-00001"], to="items.xlsx")
```

With `to=`, the report streams straight to the file (written to a temporary
file first, then renamed, so a failed download never leaves half a file) and
`report()` returns the path.

| Argument | What it does |
|---|---|
| `endpoint` | A report's endpoint ID (`ITEMS_REPORT`, `ACTIVE_PACKAGES_REPORT`, ...) or path. |
| `licenses` | One license or a list of up to 20. Defaults to the client's default license. More than 20 raises `ValueError`. |
| `format` | `"csv"`, `"xlsx"`, `"json"` or `"googleSheets"`. Defaults to the extension of `to` (`.csv`, `.xlsx`, `.json`), else `"csv"`. |
| `to` | File to write. |
| `columns` | Columns to include, in order, as a list or comma-separated string. Each report has its own default set. An unknown name fails with a 400 that lists the valid ones. |
| `filter`, `filter_logic`, `sort` | As in [`collect()`](collections.md#arguments). |
| `row_limit` | Return only the first this-many rows. |
| `smart_list` | A Smart List's ID: one row per entry, in list order. See [A whole list as a report](#a-whole-list-as-a-report). |
| `delivery`, `email` | `delivery="email"` with `email=` asks the server to email the report instead. |
| `params` | Any other query parameters, by their spec names. |

What comes back:

| Call | Returns |
|---|---|
| `to="..."` | The `Path` written |
| no `to`, `format="csv"` or `"xlsx"` | `bytes` |
| no `to`, `format="json"` | Parsed JSON: an envelope with `data`, `filters`, `sort` and so on |
| `format="googleSheets"` | The URL of a new Google Sheet. `email=` shares it with that address. |
| `delivery="email"` | The server's delivery receipt; the report arrives by email |

Report downloads get a 5 minute timeout instead of the usual 30 seconds.

```python
# Several licenses, chosen columns, filtered and sorted, to CSV
client.report(
    "ACTIVE_PACKAGES_REPORT",
    licenses=["LIC-00001", "LIC-00002"],
    to="packages.csv",
    columns=["label", "quantity", "unitOfMeasureAbbreviation", "locationName"],
    filter=["isOnHold__eq:false"],
    sort="label:asc",
)

# Straight into memory
csv_bytes = client.report("ITEMS_REPORT", licenses="LIC-00001", format="csv")

# Emailed instead of downloaded
client.report("ITEMS_REPORT", licenses="LIC-00001", format="xlsx",
              delivery="email", email="me@example.com")
```

**Row caps.** A report returns at most 50,000 rows, and a super report
(`.../super/report`) at most 5,000. A collection larger than the cap is
rejected rather than silently cut short. Narrow it with `filter`, or pass
`row_limit` to ask for the first rows on purpose.

**Saved reports and schedules** (`/v2/saved-reports`) have no helper yet. Reach
them with `client.request()`:

```python
client.request("GET", "/v2/saved-reports")
```

### Report URLs for spreadsheets

`client.report_url()` builds a report URL with your secret key in it, for Excel
or Google Sheets to pull directly. It takes the same arguments as `report()`,
except `to`, `delivery` and `email`, and `format` defaults to `"csv"`:

```python
url = client.report_url("ACTIVE_PACKAGES_REPORT", licenses=["LIC-00001"])
```

Paste the URL into Google Sheets as `=IMPORTDATA("<url>")`, or into Excel with
**Data → From Web**. The spreadsheet refreshes from T3 whenever it reloads.

!!! warning "The URL is a credential"
    Anyone who has the URL can use your secret key, for anything the key can
    do. Every call logs a warning to remind you.

    Rotating a key keeps the same key value, so it does not cut off a leaked
    URL. **Deleting the key** (`t3api keys revoke KEY`) is the only way.
    Consider a separate key just for spreadsheet URLs, so you can revoke it
    without breaking your scripts.

`report_url()` sends no request. It needs a secret key; with a JWT it raises
`T3Error`, because a JWT in a URL would stop working within 24 hours.

From the command line: `t3api report ACTIVE_PACKAGES_REPORT -l LIC-00001 --url`.

## Smart Lists

A Smart List is a list of **handles** kept on the T3 server, usually Metrc tag
labels. T3 resolves the list to the objects those handles stand for. It's the
quickest way from a column of scanned labels to full package records, and the
list can be shared with everyone on the license.

`client.smart_lists` wraps `/v2/smart-lists`.

### From a CSV to packages

```text title="labels.csv"
label
1A4000000000000000000001
1A4000000000000000000002
1A4000000000000000000003
```

```python
with t3.connect() as client:
    sl = client.smart_lists.from_csv(
        "labels.csv",
        column="label",
        license="LIC-00001",
        endpoint="METRC_ACTIVE_PACKAGES",
        name="Room A",
    )
    packages = sl.resolve()
    t3.to_csv(packages, "room-a-packages.csv")
```

`endpoint` is the collection the list resolves against by default. `name`
defaults to the file name. A TSV file works the same way.

### Creating lists

| Method | Creates a list from |
|---|---|
| `create(name, license=None, endpoint=None, visibility="USER", handles=None, metadata=None)` | A list of handles (strings) or entry dicts |
| `from_csv(path, column, *, name=None, license=None, endpoint=None, visibility="USER")` | One column of a CSV or TSV file |
| `from_rows(rows, field, *, name, license=None, endpoint=None, visibility="USER")` | One field of each row, e.g. from `collect()`. Dotted paths such as `item.name` work. |

- `license` defaults to the client's default license.
- `visibility="USER"` keeps the list to yourself. `"LICENSE"` lets anyone on
  the same Metrc hostname with access to the license read the list and add,
  remove and scan entries. Only the creator can rename or archive it.
- Handles are trimmed, blanks are dropped, and repeats are skipped. Matching
  ignores case and surrounding whitespace, and so does the repeat check.
- An entry can be a dict with more than a handle, such as
  `{"handle": "1A4000000000000000000001", "name": "Vault shelf 3"}`.
- A list can hold any number of entries. Each request carries at most 5,000,
  so `create()`, `add()`, `remove()` and `scan()` send larger batches in
  chunks.

Each of these returns a `SmartList`.

### Working with a list

A `SmartList` has the list's fields and the `client.smart_lists` methods bound
to its ID:

```python
sl.id, sl.name, sl.license, sl.endpoint     # common fields
sl["entryCount"]                             # any field, from sl.data

sl.add(["1A4000000000000000000004"])         # {"created": 1, "updated": 0}
sl.remove(["1A4000000000000000000001"])      # counts, plus handlesNotFound
sl.scan(["1A4000000000000000000002"])        # mark as scanned
sl.entries()                                 # every entry, in the order added
sl.update(name="Room A (done)")              # change fields, e.g. archived=True
sl.refresh()                                 # reload from the server
```

To find an existing list:

```python
lists = client.smart_lists.list(license="LIC-00001")
sl = client.smart_lists.get(lists[0]["id"])
```

`list()` also takes `visibility=`, `endpoint=` and `archived=`.

`list()`, `entries()` and the resolve methods below read every page before
they return. The server pages these by cursor, so pages come one after another
rather than in parallel as collections do.

### Resolving

`resolve()` returns the objects the list's handles stand for, in the order the
entries were added:

```python
packages = sl.resolve()
superpackages = sl.resolve("METRC_ACTIVE_SUPERPACKAGES")
slim = sl.resolve(mask=["label", "item.name", "quantity"])
```

Each collection matches on one field, decided by the server: `label` for
packages, plants and tags; `packageLabel` for transferred packages;
`manifestNumber` for transfers; `name` for items, harvests, plant batches and
strains. A list can be resolved against any of the collections T3 supports for
Smart Lists, not just its default. `include=` attaches related data, and is only
accepted with a `/super` collection.

**All or nothing.** If any handle matches no object, or more than one,
`resolve()` raises `SmartListResolveError` once it has read the whole list. Its
`errors` holds one dict per problem handle, with `handle`, `reason`
(`NOT_FOUND` or `AMBIGUOUS`) and `matchCount`:

```python
try:
    packages = sl.resolve()
except t3.SmartListResolveError as exc:
    for problem in exc.errors:
        print(f"{problem['handle']}: {problem['reason']} ({problem['matchCount']} matches)")
```

Fix the CSV, `sl.remove()` the bad handles, or resolve against a different
collection (for example inactive packages) and try again.

**Every entry's status.** `resolve_entries()` takes the same arguments and
never raises for a bad handle. It returns every entry, in the order added,
with three fields added: `status` (`FOUND`, `NOT_FOUND` or `AMBIGUOUS`),
`matchCount`, and `object`, the object when `status` is `FOUND` and `None`
otherwise. `mask=` and `include=` apply to `object`.

```python
entries = sl.resolve_entries()
found = [e["object"] for e in entries if e["status"] == "FOUND"]
missing = [e["handle"] for e in entries if e["status"] == "NOT_FOUND"]
```

### A whole list as a report

`smart_list=` on [`report()`](#downloading) and [`report_url()`](#report-urls-for-spreadsheets)
scopes a report to a list, by sending `smartListId`. The file has one row per entry, in the order the
entries were added, formatted as the report formats any row, and comes in one
request:

```python
client.report(
    "ACTIVE_PACKAGES_REPORT",
    licenses=sl.license,
    smart_list=sl.id,
    to="room-a.xlsx",
)
```

- Pass the list's license, and only that one.
- `filter`, `filter_logic`, `sort` and `row_limit` can't be used with it: the
  list picks the rows.
- The report's row cap applies (50,000, or 5,000 for a super report).
- It's all or nothing too: if any entry matches no row, or more than one, it
  raises `SmartListResolveError` listing the first 1,000 problem handles.
- A `report_url()` with `smart_list=` reads the list each time the spreadsheet
  refreshes, so it follows the list as entries are added and removed.

**When Smart Lists don't fit**, for example matching on a field the server
doesn't match on, or on several columns at once, load the collection and use
[`t3.filter_rows()`](local-data.md#filtering-against-a-csv) instead.

**COA extraction** has no helper yet. Call the route directly:
`client.post(f"/v2/smart-lists/{sl.id}/coa-extraction", json={...})`,
with the body the [T3 API docs](https://api.trackandtrace.tools/v2/docs) describe.

### From the command line

```bash
t3api smart-lists create labels.csv --column label --endpoint METRC_ACTIVE_PACKAGES --name "Room A"
t3api smart-lists list -l LIC-00001
t3api smart-lists resolve <list-id> -o room-a.csv
t3api report ACTIVE_PACKAGES_REPORT -l LIC-00001 --smart-list <list-id> -o room-a.xlsx
```

`create` prints the new list's ID on stdout, so a shell script can capture it.
If `resolve` or `report --smart-list` fails, it prints a table of the handles
that didn't resolve.

### The old tag list names

Smart Lists were called tag lists before 2.3. The 2.2 names still work as they
did. Each one warns and names its replacement: a `DeprecationWarning` from
Python, or a message on stderr from the `t3api` command.

| 2.2 name (deprecated) | Use instead |
|---|---|
| `client.tag_lists` | `client.smart_lists` |
| `t3.TagList` | `t3.SmartList` |
| `t3.TagListResolveError` | `t3.SmartListResolveError` |
| `report(tag_list=...)`, `report_url(tag_list=...)` | `smart_list=...` |
| `t3api_utils.tag_lists` | `t3api_utils.smart_lists` |
| `t3api tag-lists ...` | `t3api smart-lists ...` |
| `t3api report --tag-list` | `t3api report --smart-list` |

`TagList` and `TagListResolveError` are the same classes as `SmartList` and
`SmartListResolveError`, so `except t3.TagListResolveError` still catches every
resolve failure. The old names keep their 2.2 behavior in full: `tag_list=`
still sends `tagListId`, and errors from the old names still carry the code
`TAG_LIST_UNRESOLVED_ENTRIES` rather than `SMART_LIST_UNRESOLVED_ENTRIES`.

Python hides `DeprecationWarning` outside `__main__` by default. To find every
old name in a project, run it with `python -W default::DeprecationWarning`.

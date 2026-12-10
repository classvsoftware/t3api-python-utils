# Changelog

## 2.3.0

Tag lists are now called Smart Lists. This release adds the Smart List names
and keeps every 2.2 tag list name working as a deprecated alias, so 2.2 code
runs unchanged. Each old name raises a `DeprecationWarning` that names its
replacement. Python shows these only for code in `__main__` by default; run
with `python -W default::DeprecationWarning` to see every use in a project.

### Added

- **`client.smart_lists`** (`t3api_utils.smart_lists.SmartLists`), with the
  same methods as `client.tag_lists` had: `list()`, `get()`, `create()`,
  `from_csv()`, `from_rows()`, `update()`, `add()`, `remove()`, `scan()`,
  `entries()`, `resolve()` and `resolve_entries()`. It calls
  `/v2/smart-lists` and returns `t3.SmartList` objects.
- **`smart_list=` on `report()` and `report_url()`**, which sends
  `smartListId`, and **`--smart-list` on `t3api report`**.
- **`t3api smart-lists list`, `create` and `resolve`.**
- **`t3.SmartListResolveError`**, raised when a Smart List doesn't resolve.
  Its `code` is `SMART_LIST_UNRESOLVED_ENTRIES`, or
  `TAG_LIST_UNRESOLVED_ENTRIES` when the call used an old name. A 422 with
  either code becomes this error.
- **`t3api_utils.smart_lists`**, the module behind `client.smart_lists`.

### Deprecated

These 2.2 names still work exactly as they did, and warn:

| 2.2 name | Use instead |
|---|---|
| `client.tag_lists` | `client.smart_lists` |
| `t3.TagList` | `t3.SmartList` |
| `t3.TagListResolveError`, `t3api_utils.errors.TagListResolveError` | `t3.SmartListResolveError` |
| `tag_list=` on `report()` and `report_url()` | `smart_list=` |
| the `t3api_utils.tag_lists` module and every name in it | `t3api_utils.smart_lists` |
| `t3api tag-lists list`, `create` and `resolve` | `t3api smart-lists ...` |
| `t3api report --tag-list` | `t3api report --smart-list` |

- `client.tag_lists` and `tag_list=` keep their 2.2 behavior in full:
  `tag_list=` still sends `tagListId`, and resolve errors from either still
  carry `TAG_LIST_UNRESOLVED_ENTRIES`.
- `TagList` and `TagListResolveError` are the same classes as `SmartList` and
  `SmartListResolveError`, so `isinstance()` checks and
  `except t3.TagListResolveError` keep working.
- Passing both `smart_list=` and `tag_list=` raises `ValueError`, and both
  `--smart-list` and `--tag-list` is an error.
- The old CLI names print a warning on stderr and are hidden from `--help`.
- `TagList` and `TagListResolveError` are no longer in `t3api_utils.__all__`,
  so `from t3api_utils import *` doesn't bring them in. Import them by name.

### Changed

- **The docs say Smart Lists.** The guide page moved from
  `guide/reports-and-tag-lists/` to `guide/reports-and-smart-lists/`, and the
  reference page from `reference/tag-lists/` to `reference/smart-lists/`. The
  old URLs redirect to the new pages.
- **Refreshed the bundled spec.**
  - The spec publishes the list routes as `/v2/smart-lists/...` and no longer
    lists `/v2/tag-lists/...`. `client.tag_lists` and `t3api tag-lists` still
    call `/v2/tag-lists` and keep working, but a `/v2/tag-lists` path passed to
    `client.get()`, `post()` or another spec-checked call raises
    `UnknownEndpoint`. Use the `/v2/smart-lists` path instead.
  - New `POST /v2/smart-lists/{smart_list_id}/move`. `client.smart_lists` has
    no method for it yet; call it with `client.post()`.
  - New Metrc write routes, each with its `inputs` and `source-packages`
    lookups where the spec has them: `/v2/packages/pre-treat`,
    `/v2/packages/report-adulterations`, `/v2/packages/change-external-ids`,
    `/v2/processingjobs/create`, `/v2/processingjobs/adjust` and
    `/v2/sales/daily/record`.
  - New `/v2/transfers/templates/create/destinations` and `.../transporters`
    lookups, and the `/v2/write-queue/...` routes.
  - Endpoint kinds: 191 collection (+7), 151 object (+7), 92 metrc_write (+7),
    83 report, 32 immediate_write (+4), 5 file, 138 other (+11).

## 2.2.0

For the T3 API's new tag list paging. Upgrade before using tag lists against
it: 2.1.0 reads only the first page of `list()`, `entries()` and `resolve()`,
and its `resolve()` returns the entries rather than their objects.

### Changed

- **Tag lists page by cursor.** `client.tag_lists.list()`, `entries()` and
  `resolve()` send each page's `nextCursor` back as `cursor` while `hasMore`
  is true, as the API now requires; it no longer accepts `page` or returns
  `totalPages` on these routes. Pages are read one after another rather than
  in parallel. `list()` and `entries()` ask for 500 rows a page (was 100). A
  response without `data` and `hasMore` raises `SpecError` instead of being
  read as one page.
- **`resolve()` keeps its contract**: the objects in the order the entries
  were added, or `TagListResolveError` when any handle matched zero objects or
  several. The server now answers every page with a 200 and a status per
  entry, so `resolve()` raises once it has read the whole list. `errors` keeps
  its shape (`handle`, `reason`, `matchCount`) and lists every failing handle,
  and `code` is `TAG_LIST_UNRESOLVED_ENTRIES`. `status_code` is now 200 and
  `response` is the last page's; both were the server's 422.
- **No list size limit.** A tag list can hold any number of entries, so
  `create()` no longer warns about lists of more than 5,000. Each request
  still carries at most 5,000, and larger batches are still sent in chunks.
  `t3api_utils.tag_lists.ENTRIES_PER_REQUEST` is the new name for
  `MAX_ENTRIES`, which still works.
- **Refreshed the bundled spec.**
  - The three tag-list `GET` routes are now cursor-paginated, so they're
    classified as `other` rather than `collection`, and `collect()` no longer
    accepts them. Use `client.tag_lists`.
  - 80 of the 85 Metrc write routes now have endpoint IDs, so
    `client.post("METRC_DISCONTINUE_ITEM", ...)` works as well as the path,
    and labels in messages read
    `POST /v2/items/discontinue (METRC_DISCONTINUE_ITEM)`.
  - `/super` collections declare `pageSize` at most 50, so `collect()` now
    caps their page size at 50.
  - 58 report routes take `tagListId` (see `tag_list=` below).
  - Metrc write routes take `applyDynamicConfirmation`, which has T3 confirm
    the write with Metrc before answering. Pass it with
    `params={"applyDynamicConfirmation": "true"}`.

### Added

- **`resolve_entries()`** on `client.tag_lists` and `TagList`: every entry,
  in the order added, with `status` (`FOUND`, `NOT_FOUND` or `AMBIGUOUS`),
  `matchCount` and `object` (the object when `FOUND`, else `None`). It never
  raises for a bad handle. Takes the same arguments as `resolve()`.
- **`tag_list=` on `report()` and `report_url()`, and `--tag-list` on
  `t3api report`**: one report row per entry, in list order, in one request.
  Pass the list's license, and no `filter`, `filter_logic`, `sort` or
  `row_limit`. If any entry matches no row or several, the server answers 422
  and the library raises `TagListResolveError` with the first 1,000 in
  `errors`.

## 2.1.0

Changes from writing and testing the T3 example scripts against 2.0.1.

### Changed

- **A license number the login doesn't have now raises `t3.UnknownLicense`**
  before anything is sent, on production as well as in the sandbox. 2.0.1
  only warned, and only in the sandbox. The first call that names a license
  (with `license=`, `licenses=` or the default license) lists the login's
  licenses once with `GET /v2/licenses`; `exc.license` and `exc.known` hold
  the number given and the login's numbers. Every client method is covered,
  including `bulk()` (checked once, before the first row), `download()`,
  `report()`, `report_url()` and `client.tag_lists`. The check is skipped
  where the spec marks `licenseNumber` optional (`/v2/saved-reports`, where it
  filters), and when the license list can't be loaded.
- **Network failures raise `t3.NetworkError`**, a `T3Error`, instead of raw
  `httpx2` exceptions, once retries are used up. The `httpx2` exception is
  `__cause__`. `maybe_sent` is `False` when the connection failed before the
  request went out, and the message of a write that may have gone through
  says to check before sending it again. Code that caught
  `httpx2.TransportError` (or `ReadTimeout` and the like) around client calls
  should catch `t3.NetworkError` instead. `client.http` still raises `httpx2`
  exceptions.
- **`RowResult.error`** is typed `T3Error | None` (was `APIError | None`), since
  a row can now hold the `NetworkError` that stopped a run.
- **`read_rows()` returns `t3.Row` objects**: dicts with a `line` attribute
  (see Added). They compare equal to plain dicts. A JSON Lines value that
  isn't an object becomes `{"value": ...}`, as in JSON files.
- **`read_rows()` skips CSV and TSV lines whose cells are all empty** (`,,,`,
  which spreadsheets often leave at the end), as it already skipped blank
  lines. `filter_rows()` match files skip them too, instead of warning that
  they matched nothing.
- **Default export names** (`to_csv()` and `to_json()` without a path, or with
  a folder) use the license only when the rows share one, and `multiple` when
  they hold several; 2.0 used the first row's. The data model likewise comes
  from the rows only when they share one, else `rows`.

### Fixed

- **`bulk()` keeps its `log_to` file when a run stops on an exception**: an
  `AuthError`, a `NetworkError`, Ctrl-C at a prompt or mid-run. The rows being
  sent are marked `failed` with a message saying they may have gone through
  (or `not_sent` when nothing was sent, or during validation), every later row
  is `not_sent`, and the exception is raised again. Before, the file wasn't
  written at all, so there was no record of which rows had been submitted.
- **`page_size` is capped at the endpoint's maximum.** `collect()` and
  `iter_rows()` lower it to the `maximum` the spec declares for an endpoint's
  `pageSize`, so the default of 100 doesn't get a 400 from endpoints that
  allow fewer rows per page.
- **`t3.flatten`** is exported from the top-level package, as the reference
  docs already said.
- **`read_rows()` on JSON Lines** failed on files written by
  `to_json(lines=True)` when a value held U+2028, U+2029 or U+0085: it split
  lines on those characters too. It now splits on newlines only.
- **`read_rows()` on a CSV or TSV that starts with blank lines** took the
  blank line as the header. It now uses the first line with content.

### Added

- **`name=` on `to_csv()` and `to_json()`** replaces the data model part of the
  default file name: `t3.to_csv(rows, "output/", name="licenses")` writes
  `output/licenses__<license>__<time>.csv`. It has no effect when the path is a
  file, so a script can pass its `--output` value through either way.
- **`Row.line`** on rows from `read_rows()`: the line each row starts on in the
  file, counting from 1 as a text editor does, for CSV, TSV and JSON Lines
  (`None` for JSON). It stays right after blank lines and quoted cells that
  span several lines. Use it in messages such as `f"line {row.line}: ..."`.
- **`t3.UnknownLicense`, `t3.NetworkError` and `t3.Row`** in the top-level
  package.

## 2.0.1

Fixes and additions from porting the T3 example scripts to 2.0. Use this
release instead of 2.0.0.

### Fixed

- **`bulk()` on list routes.** Most Metrc write routes (68 of 85) take a JSON
  list, even for one object, and answer a bare object with an unexplained
  HTTP 500. `bulk()` sent every row as an object, so on those routes every row
  came back `invalid`. It now wraps each row in a list where the spec says the
  body is one. You still pass one dict per object.
- **Production licenses in the sandbox.** `connect(sandbox=True)` kept
  `T3_LICENSE` or the profile's license, and the sandbox answers a request
  for a license it doesn't have with an empty 200, so scripts quietly found
  nothing. In the sandbox those defaults are now ignored (an explicit
  `connect(license=...)` still counts), `enter_sandbox()` clears
  `client.license`, and a call naming a license the sandbox session doesn't
  have logs a warning.
- **Dry-run wording.** A dry run is static validation: format, required fields
  and types, not whether the records a request names exist. The docs,
  docstrings and `BulkResult.summary()` now say so. `summary()` reads
  `12 passed validation, 1 failed validation` rather than `12 valid, 1 invalid`
  (the row statuses themselves are unchanged), and lists statuses in pipeline
  order: passed validation, failed validation, submitted, failed, not sent.

### Added

- **`bulk(submit="ask")`** validates every row, shows the route, license,
  counts and any failures (and says "sandbox" in the sandbox), then asks
  whether to submit, default no. Without a terminal it raises `NotInteractive`
  before sending anything. A script can map its flag in one line:
  `submit=True if args.yes else "ask"`. On routes with no dry run it asks
  instead of needing `confirm=True`.
- **`bulk(batch_size=N)`** sends up to N rows per request on list routes. A
  failed request marks every row in it. The default stays 1.
- **`dynamic=True`** on `post()`, `put()`, `patch()`, `delete()` and `bulk()`
  sends `applyDynamicValidation=true`, for the routes that offer it.
- **A warning when a `json=` body's shape doesn't match the route**: an object
  sent to a list route, or a list to an object route.
- **`t3.confirm()`, `t3.ask()` and `t3.choose()`**, public prompts that match
  the library's pickers and raise `NotInteractive` without a terminal.
  `confirm()` defaults to no. `ask(parse=float)` asks again until `parse`
  succeeds. `choose()` (the existing picker, now exported) turns filtering on
  for more than 10 items unless `filterable=` says otherwise. New guide page:
  Prompts and pickers.
- **Sandbox:** the `T3_SANDBOX` environment variable (`1`, `true`, `yes` or
  `on`), a global `t3api --sandbox` option for the data commands,
  `client.sandbox`, `client.hostname` (the Metrc hostname, from `whoami`), and
  an INFO log line on entering the sandbox. `t3api whoami` shows a `sandbox`
  row there.
- **`client.download(endpoint, to, ...)`** streams a `file` endpoint (manifest
  and COA PDFs, item photos) to disk through a temporary file that's renamed
  when complete, so a failed download never leaves a partial file.
- **`include=`** on `collect()`, `iter_rows()` and `get()` for super
  endpoints, sent as a repeated parameter (the server rejects a comma-joined
  one). Values the spec doesn't list are warned about.
- **`to_csv()` and `to_json()` accept a folder**: an existing folder, or a
  path ending in `/`, gets the default `<dataModel>__<license>__<time>` file
  name inside it.
- `Endpoint.body_type` / `Endpoint.body_is_array` and `Param.choices` in the
  spec registry.
- Docs: array bodies, uploads with `files=`, downloads, super collections and
  `include`, and the difference between `bulk(confirm=True)` and
  `submit="ask"`.

### Changed

- `connect(sandbox=True)` now calls `whoami` once even with `validate=False`,
  to log the sandbox hostname.

## 2.0.0

A hard-break rewrite. No 1.x import path still works, and there is no
compatibility layer. The [migration guide](https://classvsoftware.github.io/t3api-python-utils/migration/)
maps every 1.x name to its replacement and shows the example scripts before
and after.

### Highlights

- **`t3.connect()`** is the one way in. It finds a credential (argument, then
  `T3_SECRET_KEY` / `T3_JWT`, then the saved profile, then an interactive
  login only when a person can answer), validates it, and returns a
  `T3Client`. Scripts get from `import` to data in three lines.
- **Secret keys first.** `t3api login` creates a T3 secret key from your Metrc
  login and saves it to a named profile, with the secret in the OS keyring.
  The Metrc password is never stored. `client.secret_keys` and `t3api keys`
  list, create, rotate and revoke keys. JWTs remain as a fallback.
- **Spec-driven endpoints.** Endpoints are named by T3 endpoint ID
  (`METRC_ACTIVE_ITEMS`) or path, checked against the T3 OpenAPI spec at
  runtime. A live copy is fetched and cached per host, with the spec bundled
  in the package as a fallback, so new endpoints work without a release.
  Missing required parameters fail before any request is sent.
- **Collections:** `client.collect()` loads every page of any of the 187
  paginated endpoints in parallel behind one shared rate limiter; 1.x's
  picker found 138. `client.iter_rows()` streams large collections. Rows are
  plain dicts, exactly as the API returns them.
- **Safe writes.** Metrc writes are a dry run unless `submit=True`. Routes
  with no dry run reject `submit=`. `client.bulk()` validates every row before
  submitting any, and can log each row's outcome to CSV.
- **Server-side reports:** `client.report()` downloads any of the 83 report
  endpoints as CSV, XLSX, JSON or a Google Sheet, for up to 20 licenses.
  `client.report_url()` builds a secret-key URL for spreadsheets to pull.
- **Tag lists:** `client.tag_lists` creates lists from a CSV column or rows and
  resolves them to packages, items, harvests and more, with per-handle errors
  when something doesn't match.
- **A `t3api` command** for login, profiles, keys, default license, endpoint
  search, `pull` (collection to CSV/JSON or the inspector), `report`,
  `tag-lists`, `inspect` and `spec info` / `spec refresh`.
- **Local helpers:** `t3.filter_rows()` (indexed, with dotted paths),
  `t3.to_csv()` (UTF-8 with BOM for Excel, lists as JSON), `t3.to_json()`
  (optionally JSON Lines), `t3.read_rows()`, and `t3.pick_file()`.
- **The Textual inspector** is kept as `t3.inspect()`, behind the optional
  `[tui]` extra.
- **Errors keep their response.** Every `APIError` has `status_code`,
  `detail`, `errors`, `code` and the `response`; 1.x always reported
  `status_code=None`. Auth errors say whether to rotate a key or log in again.
- Runs the same on Linux, macOS, Windows and in Jupyter. CI covers all three
  operating systems on Python 3.12 and 3.13, with 100% line and branch
  coverage.

### Fixed (compared with 1.x)

- Writes are no longer retried after a 5xx or a timeout, and a POST that gets
  a 400 is sent once, not three times. Reads retry only on connection errors,
  429, 502, 503 and 504, honouring `Retry-After`.
- The rate limiter really limits: 1.x let 20 requests through in 0.2 seconds.
- HTTP debug logging masks auth headers, secret keys in paths and queries, and
  password, OTP, OTP seed, secret key and token fields in bodies. 1.x logged
  credential-login bodies, password included.
- Secret keys are sent in the `X-T3-API-Key` header instead of the URL.
- Exported CSV lists are JSON text instead of Python reprs.

### Removed

- The async `T3APIClient`, its sync wrappers, `send_api_request`, the
  `request_*` helpers and the `get_collection` / `load_all_data_*` /
  `parallel_load_*` family. Use `T3Client` methods, or `client.http` for the
  configured `httpx2.Client`.
- `get_authenticated_client_or_error()` and the other ~22 auth functions,
  including the `*_with_validation` variants.
- API-key auth (`/v2/auth/apikey`, `API_KEY`, `API_STATE_CODE`).
- The `.t3.env` file, `ConfigManager` and the 37 `EnvKeys`. 2.0 reads eight
  environment variables: `T3_SECRET_KEY`, `T3_JWT`, `T3_PROFILE`,
  `T3_LICENSE`, `T3_API_HOST`, `T3_SPEC`, `T3_LOG_HTTP`, `T3_LOG_FILE`.
- DuckDB and pyarrow, and the `db/` module (relational tables, schema export).
- `interactive_collection_handler` and the numbered menu, `match_collection_from_csv`,
  `save_collection_to_*` / `save_dicts_to_*`, `pick_collection`.
- The `MetrcObject`, `MetrcCollectionResponse` and other TypedDicts.
- The public `style/` module and `logging.setup_logging()`.
- The `intro.py` tutorial, now the Getting started docs page.
- Dependencies: `httpx` (replaced by `httpx2`), `duckdb`, `pyarrow`,
  `questionary`, `python-dotenv`, `certifi`.

### Packaging

- Still published as `t3api-utils`, imported as `t3api_utils`, for Python
  3.12 or later. License GPL-3.0-only. Built with `uv_build`.
- Core dependencies: `httpx2`, `rich`, `typer`, `keyring`, `platformdirs`,
  `pyotp`, `tomli-w`. Textual is no longer installed by default; it's in the
  `[tui]` extra.

## 1.5.0

Final 1.x release. 1.x is frozen: no further releases or fixes. Pin
`t3api-utils<2` to keep using it.

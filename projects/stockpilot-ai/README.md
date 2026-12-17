# StockPilot AI

### AI-Powered Inventory Management & Smart Demand Forecasting

StockPilot AI is a Python-based inventory management application that integrates **Google Gemini** to provide intelligent inventory analysis and natural-language recommendations.

The project demonstrates how a generative AI model can be integrated into a database-backed business application while keeping quantitative calculations deterministic and verifiable.

## Core Capabilities

**1. Gemini AI Inventory Assistant**

Users can ask questions about inventory levels, products requiring attention and restocking priorities. The application constructs a structured inventory snapshot and provides it to the Gemini API for natural-language analysis.

**2. Smart Demand Forecasting**

The forecasting module calculates average daily demand from explicitly tracked sales days within a 28-day lookback window. At least seven complete tracking days are required before producing a forecast.

**3. Restocking Recommendations**

The application calculates estimated demand, stock coverage and suggested reorder quantities using lead-time and safety-stock arguments in Python (currently seven days each; no configuration UI).

**4. Inventory and Sales Management**

Users can manage products, record sales, track stock movements and review historical sales data.

**5. Authentication and Automated Testing**

The application includes administrator authentication, CSRF protection, database migrations and automated tests.

## Technical Architecture

```text
User / Web Interface
        |
        v
FastAPI Application
        |
        +---- Inventory & Sales Services
        |           |
        |           v
        |     SQLAlchemy / SQLite
        |
        +---- Demand Forecasting
        |           |
        |           v
        |     Python Calculations
        |
        +---- AI Inventory Assistant
                    |
                    v
             Inventory Snapshot
                    |
                    v
             Google Gemini API
                    |
                    v
           Natural-Language Answer
```

## Verification

Latest Phase 6 verification: **254 passed, 1 warning** (177 baseline cases plus 77 historical import cases). The remaining warning is the existing Starlette/httpx deprecation warning. Run the full suite using the command below to verify your environment.

The automated tests cover inventory workflows, sales tracking, forecasting and AI assistant integration. Mocked AI tests verify application behavior independently of live Gemini API availability.

## Application Screenshots

### Inventory Dashboard
![StockPilot AI Dashboard](docs/screenshots/dashboard.png)

### Gemini AI Assistant
![Gemini Inventory Assistant](docs/screenshots/ai-assistant.png)

### Smart Demand Forecasting
![Demand Forecasting Dashboard](docs/screenshots/forecast.png)

## Installation, Configuration and Technical Documentation

The sections below document the project's setup, database migrations, security controls and implementation history.

## Requirements

- Python 3.13
- PowerShell (commands below assume the repository is `C:\Users\User\ai-engineering` and its virtual environment is `.venv`)

## Install

From the repository root:

```powershell
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install -r .\projects\stockpilot-ai\requirements.txt
```

Use the repository-root environment at `C:\Users\User\ai-engineering\.venv`, not the separate `.venv` inside the project. Activation is optional; from the repository root you can install directly with:

```powershell
.\.venv\Scripts\python.exe -m pip install -r .\projects\stockpilot-ai\requirements.txt
```

No upgrade flag is required. The added dependencies are pinned to the versions verified in this environment: `google-genai==2.34.0` and `python-dotenv==1.2.4`. Existing dependency ranges are unchanged; no ML libraries are required.

## Configure and initialize

All entry points load `projects/stockpilot-ai/.env` through `app.config`, independently of the working directory. Existing process environment variables take precedence over `.env`, including explicitly empty values. Defaults apply only when a variable is absent. Configuration is loaded at process startup; restart after editing `.env`.

For a new installation only, copy `.env.example` to `.env` if no `.env` exists. Never overwrite an existing configuration. Set a private, securely generated `STOCKPILOT_SECRET_KEY` of at least 32 characters; the example intentionally leaves it empty. Keep that key stable across restarts. Set `STOCKPILOT_COOKIE_SECURE=false` only for local HTTP; production defaults to secure cookies and requires HTTPS.

| Variable | Requirement / default |
|---|---|
| `DATABASE_URL` | Optional; `sqlite:///./stockpilot.db` |
| `STOCKPILOT_SECRET_KEY` | Required for the web app; no default |
| `STOCKPILOT_COOKIE_SECURE` | Optional; `true` |
| `GEMINI_API_KEY` | Required only for AI answers; no default |
| `GEMINI_MODEL` | Optional; `gemini-3.1-flash-lite` |

Default and relative SQLite file paths now resolve against the **StockPilot project directory**, consistently for the web app, backups and Alembic. Absolute database URLs remain unchanged. In-memory URLs and explicit SQLite URI filenames retain their semantics.

**Compatibility:** if you previously launched from another directory with a relative database URL, set an explicit absolute `DATABASE_URL` pointing to your existing database before running any write command. This milestone does not move or modify that database.

After configuring a new installation, initialize it explicitly. For an existing database, follow the backup procedure below before upgrading:

```powershell
Set-Location C:\Users\User\ai-engineering\projects\stockpilot-ai
$env:DATABASE_URL = "sqlite:///./stockpilot.db"
..\..\.venv\Scripts\python.exe -m app.init_db
```

The database is initialized explicitly and is never seeded on startup. To add example products and their opening inventory movements, run:

```powershell
..\..\.venv\Scripts\python.exe -m app.seed
```

The seed command runs migrations and adds the sample catalog only when the database has no products. Use it only when you want sample products; it does not generate sales history.

## Run

```powershell
Set-Location C:\Users\User\ai-engineering\projects\stockpilot-ai
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Create an administrator using `..\..\.venv\Scripts\python.exe -m app.create_admin` after initialization, then open <http://127.0.0.1:8000>. The command prompts for credentials without echoing the password; no default account exists.

From the repository root, the web app can also be launched with:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir .\projects\stockpilot-ai --reload
```

Configuration is independent of working directory; Python still needs the project on its import path. Run `python -m app.<utility>` from the project directory, or provide that directory through `PYTHONPATH` when invoking utilities elsewhere.

## Gemini configuration

Provide your Gemini API key through `GEMINI_API_KEY` in the hosting environment or the project `.env`. The model remains `gemini-3.1-flash-lite`. Never put keys in source control or shell examples. Inventory pages and deterministic forecasting work without an API key; AI chat returns a safe configuration message if the key is missing.

The assistant sends a snapshot of up to 50 products and the user question to Google Gemini. Python computes all demand and reorder quantities; Gemini explains those supplied results. Model availability and account permissions are not verified by the offline tests.

### Phase 5.1.1: AI provider resilience

The same centralized configuration supplies these optional settings. Process environment variables override the project `.env`; restart the application after changing configuration. This milestone does not modify your existing `.env`.

| Variable | Default | Accepted values |
|---|---|---|
| `GEMINI_REQUEST_TIMEOUT_SECONDS` | `30` | Finite number from 0.1 to 300 seconds |
| `GEMINI_TOTAL_BUDGET_SECONDS` | `60` | Finite number from 0.1 to 600 seconds |
| `GEMINI_MAX_ATTEMPTS` | `2` | `1` or `2`, including the initial attempt |

The installed `google-genai==2.34.0` SDK uses **milliseconds** for `HttpOptions.timeout`; application seconds are converted to milliseconds. Each attempt uses the smaller of its configured timeout and the remaining total budget. Async cancellation bounds provider I/O and retry waits together, including a stalled provider call. The public service remains synchronous for the existing FastAPI worker-thread handler. Local client setup is checked against the budget before sending; synchronous setup cannot be preempted by async cancellation. Resource cleanup has a separate allowance of up to one second for async close, followed by local synchronous close. Snapshot building and prompt preparation are outside this provider budget.

Only HTTP 500, 502, 503, 504, request timeouts (including 408), and transient network failures are retried. The delay uses exponential backoff with jitter: 0.25–0.5 seconds before the second attempt. SDK retries are explicitly limited to one attempt so application retries do not multiply SDK retries.

HTTP 429 is handled separately: retry only when a valid `Retry-After` seconds value or HTTP date is supplied and the wait fits the remaining budget. The wait is at least the larger of that value and the jittered backoff; a past date means no additional provider-mandated delay. Missing/invalid headers or waits exceeding the budget return the rate-limit message immediately. Authentication, invalid requests, initialization failures, empty answers and unexpected errors are not retried. **A retry can cause additional billable API usage**, even if the first request timed out after reaching the provider. This is a read-only explanation request; no inventory action is retried.

| Failure | Application HTTP status | Safe user message |
|---|---|---|
| Deadline/timeout | 504 | The AI request timed out. Please try again. |
| Rate limit | 429 | The AI service is rate-limited. Please try again later. |
| Provider authentication (401/403) | 502 | The AI service could not authenticate. Please contact the administrator. |
| Other provider 4xx | 502 | The AI service could not process this request. Please try a different question. |
| Missing/invalid local configuration | 503 | The AI service is not configured correctly. Please contact the administrator. |
| Provider service/empty answer/unexpected failure | 503 | The Gemini service is currently unavailable. |

Local question validation still returns 422. Authentication and CSRF requirements are unchanged. Existing chat JavaScript displays the safe `detail` as text and clears its loading state in `finally` on both success and failure.

The standard Python logger `app.ai_provider` records allowlisted error category, numeric upstream HTTP status (when available), sanitized model identifier, elapsed seconds, attempt number and lifecycle stage. Failures use WARNING, successes use INFO (enable INFO for this logger in your deployment logging configuration). These fields are included in the formatted message and attached to the log record for structured handlers. No raw provider messages, payloads, exception tracebacks, keys, prompts or inventory snapshots are logged by this boundary. Client initialization uses attempt zero. The browser receives allowlisted messages only, even if an internal exception contains sensitive text.

Tests mock all Gemini traffic and retry waits, exercise cancellation with a stalled async mock, and verify the installed SDK using in-memory HTTP transports. Run the complete suite with the repository-root virtual environment as shown below. For manual verification, start the local app and check sign-in/AI page rendering without submitting chat. An authenticated chat submission calls the live provider and may incur usage; perform that separately only when intended. Check WARNING logs for sanitized status/category/attempt fields if a failure occurs. No successful live generation or provider recovery is claimed by the offline suite.

## Test

From the project folder:

```powershell
..\..\.venv\Scripts\python.exe -m pytest
```

The tests use a temporary SQLite database and cover product creation, duplicate SKU rejection, stock adjustment validation and history, low-stock calculations, and persistence across database sessions.

## Milestone 2A: Sales history

Sales are recorded separately from manual stock corrections and supplier receipts. Each sale stores the product, quantity, sale date, unit selling price snapshot, and creation timestamp. Recording a sale reduces stock and writes a sale-specific inventory movement in the same database transaction. If any part fails, all changes roll back.

After updating an existing installation, initialize the database from the project directory to create the new sales tables:

```powershell
Set-Location C:\Users\User\ai-engineering\projects\stockpilot-ai
..\..\.venv\Scripts\python.exe -m app.init_db
```

The current `app.init_db` command runs Alembic upgrades, not a standalone `create_all` initialization. Back up existing databases before applying upgrades as described below. No sales demo data is generated. The existing `app.seed` command adds sample products only when the catalog is empty; it does not create sales records.

Open <http://127.0.0.1:8000/sales> to enter sales and review daily summaries. Each product/date must be explicitly marked fully tracked before its total is presented as observed demand. You can mark a verified no-sale date as complete, which records demand as zero. A date without this marker remains unknown; any sale quantity on an incomplete date is shown as a recorded partial total, not as complete demand. The current application also provides the deterministic forecasting baseline described below; no trained ML model is included.

Run the full test suite, including sales transaction, data coverage, persistence, and existing inventory tests, with:

```powershell
..\..\.venv\Scripts\python.exe -m pytest
```

## Troubleshooting

- **`No module named ...`**: activate the repository `.venv` and install `requirements.txt` as shown above.
- **`Form data requires "python-multipart"`**: install project requirements; this package is needed for HTML form handling.
- **Database location looks unexpected**: relative SQLite paths resolve from the StockPilot project directory. To retain a database previously selected from another directory, set an absolute `DATABASE_URL`.
- **PowerShell activation is blocked**: skip activation and invoke `..\..\.venv\Scripts\python.exe` directly.
- **Port 8000 is busy**: add `--port 8001` to the Uvicorn command.

## Milestone 2B: Integrity and migrations

Phase 5.3 extends this workflow with the corrective revision described below. Fresh installations and supported legacy databases now converge on the same schema; existing upgrades require a verified backup and an application maintenance window.

The schema is versioned with Alembic. Application startup does not migrate the database. Before upgrading an existing business database, stop the application and create a verified SQLite backup:

```powershell
Set-Location C:\Users\User\ai-engineering\projects\stockpilot-ai
$env:DATABASE_URL = "sqlite:///./stockpilot.db"
..\..\.venv\Scripts\python.exe -m app.backup_db
```

The command creates a timestamped, non-overwriting copy in `backups\` and checks its SQLite integrity. Confirm that the path is on a protected drive and that the backup is retained before proceeding. Then apply the migration explicitly:

The backup command prints both the resolved absolute source path and the generated backup path. It reserves each backup filename with an exclusive filesystem create, so a timestamp collision fails without opening the existing file. If the copy or its integrity check fails, cleanup is limited to the same filesystem object this invocation reserved.

```powershell
..\..\.venv\Scripts\python.exe -m app.init_db
```

`app.init_db` runs `alembic upgrade head`; alternatively use `..\..\.venv\Scripts\python.exe -m alembic upgrade head`. Set `DATABASE_URL` to the exact same database for the backup and migration commands. The migration preserves existing product and movement rows, creates missing sales tables, and adds nullable linkage and idempotency columns. It links an old sale to a movement only when the historical movement reason, product, quantity, and unique match identify one sale confidently. Ambiguous or unmatched historical rows remain unlinked.

The migration has no downgrade because dropping linkage or idempotency fields/tables can discard business data. To reverse an upgrade, stop the application and restore the verified pre-upgrade database backup as a whole. This also discards changes made after the backup. Do not restore over a database that has since received new business activity without first preserving that newer file.

Each displayed sale form includes a unique idempotency token. A retry with the same token is rejected with a clear message and cannot create another sale or stock deduction; a refreshed form receives a new token, so two genuine identical sales remain valid. A database uniqueness constraint protects the token across concurrent submissions. Sales, stock deduction, linked movement, and optional coverage marker commit in one transaction. SQLite foreign-key checking is enabled on every SQLAlchemy connection.

Demand summaries accept at most 3,660 inclusive dates (10 years). A tracked date with no sale is an observed zero; an untracked date remains unknown.

Install the added migration dependency and run tests from the project directory:

```powershell
..\..\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
..\..\.venv\Scripts\python.exe -m pytest
```

Migration tests build disposable SQLite databases and do not upgrade the application's configured database.

Phase 5.1 resolves relative SQLite paths from the project directory for every entry point. The backup utility prints the absolute source and destination for verification. From another directory, direct Alembic invocation must identify its configuration file, for example from the repository root:

```powershell
.\.venv\Scripts\python.exe -m alembic -c .\projects\stockpilot-ai\alembic.ini upgrade head
```

This is a write operation: back up and verify the selected database first. Alembic configuration wiring uses the shared resolver; migration revisions and schemas are unchanged by Phase 5.1.

## Phase 5.3: database migration reliability

### Revision chain and compatibility strategy

Phase 5.3 established `base -> 20261016_2b -> 20261016_3b -> 20261126_53`. Phase 6 extends that single chain with `20261126_6`.

The original `2b` imported the current ORM models and called `Base.metadata.create_all()`. As models evolved, replaying that revision could create future tables (including `users` ahead of `3b`), while leaving missing constraints and indexes unchanged on legacy tables. It also created redundant unique indexes when equivalent unique constraints already existed. SQLite legacy primary-key nullability and missing checks/indexes could therefore differ from fresh installations at the same revision.

The limited historical repair replaces only the model-dependent table bootstrap with a frozen SQLAlchemy schema in `migrations/schema_20261016.py`. The revision IDs and ordering remain unchanged. `2b` owns the four inventory/sales tables; `3b` owns users and still tolerates a users table created early by the original `2b`. Existing applied revisions are not replayed or re-stamped. The original historical sales-link matching remains in `2b`.

A forward-only revision alone cannot fix replay: the old bootstrap would still execute evolving models, potentially failing or creating future schema before the corrective revision is reached. The frozen bootstrap prevents that dependency; the new forward revision `20261126_53` repairs databases that already ran the old code. Do not edit this frozen schema for future features.

The corrective revision validates known columns/types/defaults/keys and existing records, then uses Alembic batch copies to normalize the five business tables. It restores expected nullability, check constraints, foreign keys, uniqueness and indexes, and removes the two redundant `2b` unique indexes. It preserves IDs, prices, stock, timestamps, nullable historical tokens/linkage, sales coverage and account hashes/flags. No new business fields or business rules are introduced.

Supported inputs are a fresh file; the original unversioned product/movement schema; its sales-history extension; and existing `2b`/`3b` layouts produced by this application. Unknown custom columns, indexes, constraints, views/triggers, incompatible types/defaults or invalid/orphaned/duplicate records cause an error and rollback rather than automatic data correction. Unrelated tables are not rebuilt. A custom database requires separate review; do not delete data or use `alembic stamp head` to bypass validation.

### Responsibilities and fresh installation

- Web startup opens sessions on demand; it does not create tables, migrate, seed, reset, or create accounts.
- `app.init_db` explicitly runs Alembic to head. Repeating it at head is safe and does not repeat table rebuilds.
- Alembic owns production schema creation. `Base.metadata.create_all()` appears in tests only as an isolated schema reference, never as the documented installation path.
- `app.create_admin` creates an account after initialization; it does not migrate or create tables.
- `app.seed` explicitly upgrades and adds development products only if the catalog is empty. It is optional and never runs on web startup.

Configure the project as described above, using the repository-root environment. For a **new installation**, select the intended database (prefer an explicit absolute `DATABASE_URL`) and run from the project directory:

```powershell
..\..\.venv\Scripts\python.exe -m app.init_db
..\..\.venv\Scripts\python.exe -m app.create_admin
..\..\.venv\Scripts\python.exe -m alembic current
```

The current revision should be `20261126_6` (Phase 6). An existing installation must follow the backup/upgrade sequence instead of treating its database as new. Never overwrite an existing `.env` or database to initialize the application.

### Existing installation upgrade

1. Stop the application and all database writers. Confirm the selected database via the shared configuration and an explicit absolute `DATABASE_URL` if necessary.
2. Run `..\..\.venv\Scripts\python.exe -m app.backup_db`. Verify its printed source/destination paths, retain the independent backup on protected storage, and keep the original database.
3. Run `..\..\.venv\Scripts\python.exe -m app.init_db` (equivalent to `..\..\.venv\Scripts\python.exe -m alembic upgrade head`).
4. Run `..\..\.venv\Scripts\python.exe -m alembic current` and `..\..\.venv\Scripts\python.exe -m alembic check`. Verify the revision, schema expectations and representative records before restarting writers.

SQLite upgrades acquire a write reservation with `BEGIN IMMEDIATE`. Foreign-key enforcement is disabled only on the dedicated migration connection, outside its transaction, to prevent cascading record deletion during referenced-table rebuilds. All DDL, copies and Alembic revision updates run in one explicit transaction. A final `PRAGMA foreign_key_check` must pass before commit; errors roll back the whole invocation, and enforcement is restored before closing the connection. Application connections continue to enforce foreign keys normally. The migration does not call a reset or delete the database on error.

### Backup and recovery

The existing backup utility uses SQLite's backup API rather than copying a live main file. Tests verify committed records, WAL-mode operation, exclusion of uncommitted records, integrity checks, filename-collision protection and independent opening. The backup includes the Alembic revision table. A backup is a consistent point-in-time copy, not a synchronization mechanism for later transactions.

If an upgrade fails, leave writers stopped, retain the original file and inspect the error. A validated retry after correcting the code or obtaining an approved data repair does not require dropping tables or stamping a revision. Do not assume a successful upgrade message after a failed command.

For recovery, retain the newer database and any WAL/SHM companions first. Copy a verified backup to a **separate, previously unused recovery filename**; never restore over the only copy of newer business activity. Open the recovery file independently, run SQLite `PRAGMA integrity_check` (expect `ok`) and `PRAGMA foreign_key_check` (expect no rows), and inspect representative records and `alembic_version`. Rehearse any required upgrade on that separate copy. Only after verification should an operator point `DATABASE_URL` to the recovery file and restart the application. Restoring an older backup excludes all activity after that backup; reconcile newer records separately. No restoration against the real database is performed by tests or this milestone.

### Schema verification, development conventions and limitations

Tests compare fresh Alembic initialization, supported legacy upgrades, original applied-head layouts and the documented initialization command against a separate model-created reference. They compare all business tables, column order/types/nullability/server defaults, primary/foreign keys and delete actions, unique/check constraints and indexes. Fresh upgraded schema also passes Alembic's autogeneration check. The only intentional structural difference from the model-created reference is Alembic's own `alembic_version` table. ORM Python-side defaults are not SQL server defaults; migration definitions deliberately preserve that distinction.

For future work, create a new explicit Alembic revision, review generated operations, and test both fresh replay and upgrades with populated prior layouts. Do not import current app models or call current `Base.metadata.create_all()` from a revision. Preserve the historical snapshot and applied revision IDs. Test invalid inputs, mid-copy failure rollback, preserved accounts/relationships and repeat upgrades. Add new head expectations to tests when the chain advances.

This normalization is supported and tested for online SQLite execution only. Full offline SQL generation and other database dialects are not supported for this inspection-based correction. Batch copies require a maintenance window and enough free disk space for replacement tables. Custom schema or invalid records need review rather than an automatic reset. Downgrades remain disabled; recovery uses a verified backup. Automated tests do not inspect or migrate the actual business database. The sole change to the existing 158 test cases is updating the migration test's expected head from `20261016_3b` to `20261126_53`; its data-preservation assertions remain unchanged.

## Milestone 3B: Authentication and form security

Business pages require an administrator sign-in. Passwords are stored as salted PBKDF2-HMAC-SHA256 hashes; there is no default account or password. The first administrator is created explicitly after the database has been backed up and upgraded through the normal migration process. From the project directory, configure the selected database and a long random session key, then run:

```powershell
Set-Location C:\Users\User\ai-engineering\projects\stockpilot-ai
$env:DATABASE_URL = "sqlite:///./stockpilot.db"
$env:STOCKPILOT_SECRET_KEY = (& ..\..\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))")
$env:STOCKPILOT_COOKIE_SECURE = "false" # Local HTTP development only
..\..\.venv\Scripts\python.exe -m app.backup_db
..\..\.venv\Scripts\python.exe -m app.init_db
..\..\.venv\Scripts\python.exe -m app.create_admin
..\..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The backup and migration commands above are explicit; application startup does not migrate the database. Verify the printed backup path and target database before continuing. `app.create_admin` prompts for the username and password without echoing the password, confirms it, and stores only its hash. Do not put the generated session key or administrator password in source control. Keep the same secret key between restarts so active sessions remain valid; rotate it to invalidate all sessions. For deployment, provide `STOCKPILOT_SECRET_KEY` through the hosting environment or secret manager, terminate TLS, and leave `STOCKPILOT_COOKIE_SECURE=true` (the default). Setting it to `false` is only for local plain-HTTP development.

The session cookie is HTTP-only, SameSite=Lax, secure by default, and expires after eight hours. Login and logout as well as all product, stock, sales, and coverage forms require a session CSRF token. Login failures use the same message for unknown users and incorrect passwords. A process-local limiter allows five failed attempts per client address in a 15-minute window and temporarily blocks further attempts. It is not shared between multiple workers or machines; use a shared proxy/application rate limiter before running multiple workers. Account recovery, password reset, multi-factor authentication, and a web-based account-management page are not included.

Run all tests (they configure isolated temporary SQLite databases and test-only credentials):

```powershell
..\..\.venv\Scripts\python.exe -m pytest
```


## Existing forecasting baseline

### Phase 5.2: physical stock and forecast reliability

The forecast page and Gemini snapshot report three independent dimensions:

| Dimension | Values |
|---|---|
| Physical inventory status | Out of stock = zero units; Low stock = positive units at or below minimum; In stock = above minimum |
| Forecast availability | Available after at least seven complete tracking days; otherwise Insufficient data |
| Forecast-based risk | Unavailable (`null`) without a forecast; No observed demand for confirmed zero demand; High risk when coverage is at most supplier lead time; otherwise Low risk |

Physical shortages are always displayed, including zero stock with missing history or confirmed zero demand. Completed-day counts include all completed dates in the previous 28 days even when the count is below seven. Today and older dates are excluded. Completed dates with no sales contribute observed zero demand; incomplete dates (even those with some recorded sales) remain unknown and are excluded from the average. Unavailable forecasts and reorder values remain `null` and are displayed as **Unavailable**, never zero. The sales page also shows progress below the seven-day threshold.

Summary counts have explicit scopes:

- `out_of_stock_count`, `physical_low_stock_count`, and `in_stock_count` are mutually exclusive and sum to the product total.
- `current_shortage_count` is out-of-stock plus positive low-stock products.
- `predicted_shortage_count` counts only products with positive stock and High risk forecasts, excluding current stockouts. It may overlap Low stock.
- `attention_count` is the union of current and predicted shortages, counting each product once.
- `forecast_available_count` and `insufficient_data_count` partition forecast availability independently; do not add them to physical shortage counts.
- The compatibility `high_risk_count` counts current stockouts plus predicted shortages, without counting a current stockout twice. It now includes stockouts with insufficient history or confirmed zero demand.

Gemini snapshots use the same recommendation and summary functions as the forecast page. Each product adds `physical_inventory_status`, `forecast_availability`, and `forecast_risk`, while retaining `forecast_available`, `tracked_days`, `stockout_risk`, existing demand fields, and reorder fields. The legacy `stockout_risk` label remains combined for compatibility; zero stock now always maps to Out of stock. The legacy snapshot `low_stock_count`/`is_low_stock` remain inclusive of zero stock to preserve their existing threshold meaning; use `physical_low_stock_count` for the exclusive positive-stock count. Snapshot summaries cover only its included products (at most 50), and truncation remains disclosed.

The forecast page keeps its existing cards, badge styling, responsive grid and horizontally scrollable table. It separates physical status, availability, completed tracking days and forecast risk. The formulas below, database schema, Gemini model and provider resilience are unchanged. All 130 baseline test assertions are retained; no existing assertion needed replacement. New tests document the corrected previously untested stockout cases and enforce boundary/count consistency. For manual verification, sign in and view `/forecast` and `/sales` without recording sales or submitting AI chat; review Unavailable cells, completed counts and separate physical/risk labels. Gemini snapshot checks are performed offline in tests.

The daily estimate is total sales on fully tracked days divided by the number of those days, within the 28 days before today. At least seven complete days are required. Verified zero-sale days contribute zero; incomplete days are excluded rather than assumed zero. Weekly demand is the daily estimate multiplied by seven. The forecast report rounds seven-day and thirty-day demand upward to whole units.

Reorder quantity is `max(0, max(minimum_stock, ceil(daily_demand * (lead_time_days + safety_stock_days))) - current_stock)`. Current planning defaults are seven lead-time days and seven safety-stock days, passed as Python arguments. There are no supplier-specific settings or planning environment variables.

These are deterministic calculations, not a trained machine-learning model. They do not account for trends, seasonality, holidays, stockouts or incoming orders. Historical sales import is available through the separate Phase 6 workflow below; entering a sale through the operational form still deducts current stock. ML training remains future work.

## Phase 6: historical sales import

### Architecture and ownership

Historical transactions use dedicated tables rather than extending `SalesRecord`. Existing operational sales atomically deduct stock and create linked inventory movements; imported history must never execute that path. `HistoricalSale` stores the historical product/date, quantity, original unit price, globally unique external ID, batch and CSV line. `SalesImportBatch` stores the source label, sanitized filename, SHA-256 of the original bytes, confirming administrator, timestamp, confirmation key and row counts. `HistoricalSalesCoverage` stores explicit product/date completeness with source, administrator, timestamp and verification reason. Foreign keys restrict deletion of referenced products, users and batches. The raw CSV is not retained in the database.

For a given product/date, operational sales/operational coverage and historical sales/historical coverage are mutually exclusive. Existing operational records have no external transaction IDs, so safe transaction-level matching is impossible: ambiguous overlaps are rejected rather than guessed. SQLite triggers enforce ownership on insert/update in both directions, including direct operational inserts after an import. Additional historical records are blocked once historical coverage is complete. A product/date may have records from only one historical source. Ordinary operational sales on other dates/products retain their existing behavior.

### CSV format

Download the header-only template from `/sales/import/template` after signing in. Use UTF-8, optionally with a UTF-8 BOM. All five named columns are required exactly once; their order can vary and extra columns are rejected. Illustrative rows (replace with verified data and existing SKUs):

```csv
external_sale_id,sale_date,sku,quantity,unit_price
archive/1001,2026-10-01,SP-1001,3,59.90
archive/1002,2026-10-02,SP-1002,2,249.00
```

- External IDs are stable and globally unique across all sources: 1–128 ASCII letters/digits or `._:/-`, beginning with a letter or digit. Use coordinated prefixes where sources reuse IDs. Do not rename IDs on retries.
- Dates must be exact `YYYY-MM-DD`, strictly before the application's current date. Today and future dates are rejected again during confirmation.
- SKUs must already exist, match exactly, fit 64 characters, and contain no surrounding whitespace/control characters. Imports never create products.
- Quantity is a positive whole number, at most 2,147,483,647.
- Unit price is mandatory, from 0 to 99,999,999.99, using plain non-negative decimal notation with at most two decimal places. No exponent notation, NaN, infinity, currency symbols or rounding of invalid input. Decimal arithmetic and formatting preserve cents in preview totals.
- Files are limited to **1 MiB** and **5,000 sales rows**. Individual fields are capped at 160 characters before their specific validators. Empty files, header-only files, invalid UTF-8/NUL bytes, malformed quoting, blank records and wrong field counts are rejected. A malformed/oversized file blocks confirmation, even when some records were parsed.

### Preview and confirmation

1. Open **Sales → Historical Sales Import** (`/sales/import`). Supply a consistent source label (1–100 characters) and upload the CSV.
2. Review filename, parsed row count, valid-new/invalid/duplicate/conflicting counts, validated date range, product count, new quantity, new sales value and row-level errors. New quantity/value exclude duplicates and rejected rows. Preview performs no database writes.
3. Resolve every invalid/conflicting row and file error. Otherwise, explicitly select **Confirm historical import** within 15 minutes. Confirmation never trusts submitted row data: it verifies the signed payload, administrator and session nonce, reserves SQLite's writer lock, and reruns validation against the current database.
4. Check the saved batch result and import history. The page shows the latest 20 committed batches, 50 historical records and 20 coverage declarations. A confirmed duplicate-only file records a batch with zero inserted transactions.

The signed preview contains the uploaded data, filename and source. It is integrity-protected, **not encrypted**, and is submitted in the confirmation POST rather than a URL. Only the latest preview in that session is valid; a new upload, failed confirmation or completed confirmation invalidates the previous nonce. The page uses `Cache-Control: no-store`. Do not share preview HTML or tokens. Starting a new preview in another tab invalidates the earlier one.

### Duplicates, conflicts and atomicity

An identical external ID with identical product/date/quantity/price/source is an explicit duplicate, whether within the file or in an earlier batch. It is counted and skipped. Reusing an ID with different content or source is a conflict; conflicting IDs within a file flag all affected valid rows and block the entire import. Unknown SKUs and other invalid records also block the entire import; there is no partial valid-row import mode.

Database uniqueness protects external IDs and confirmation keys. Confirmation serializes SQLite writers before revalidation, then commits batch and new historical rows together. Concurrent identical confirmations cannot insert duplicate transactions. If an operational sale wins the race, the import is rejected; if history wins, the operational sale is rejected and its stock deduction rolls back. Unexpected failures roll back all pending rows and show safe messages without raw database exceptions. Current inventory quantities and `InventoryMovement` records are never changed by historical import or historical coverage declarations.

External IDs remain the primary transaction identity: the system cannot detect the same real-world sale deliberately submitted under different IDs from the same source. Source labels and completeness assertions require trusted administrator review. Different sources cannot contribute transactions to the same product/date; neither fuzzy matching nor automatic reconciliation is provided.

### Coverage and forecasting

Imported rows show recorded historical quantity, but do **not** prove a complete day. After importing every transaction for a product/date, separately declare verified historical coverage with its matching source and a reason (1–240 characters). A declaration for a date with no historical transactions records a confirmed zero-sales day. Dates without declarations stay unknown, even when they have partial imported sales. Operational coverage remains managed by the operational workflow and cannot overlap historical ownership.

Completed historical days and completed operational days contribute through the existing daily-demand summary on separate product/date pairs. The 28 days before today, seven-completed-day minimum, daily/weekly average, stock classifications, forecast availability and reorder formulas are unchanged. History older than the window is retained but does not contribute to the current forecast. Gemini snapshots use those same calculated results; model settings, provider resilience and live-call behavior are unchanged. No ML model is introduced.

Declare coverage only after all records for that date are loaded: new historical rows cannot be appended to a completed date. Exact duplicate reimports remain safe. This phase has no automatic reopen, edit, delete, refund or reconciliation workflow. A correction requires a separate reviewed procedure; do not bypass overlap/uniqueness guards or delete operational data to force an import.

### Security, migration and recovery

Every import page/template requires an active administrator. All preview, confirmation and coverage POSTs require the existing CSRF token. Filenames are reduced to safe display names and are never used as storage paths. Imported values are HTML-escaped, never executed; the template download contains only fixed headers. Actual request bodies are limited to **3 MiB before multipart parsing**, independent of Content-Length; signed tokens are capped at 2 MiB. The framework may spool bounded multipart data temporarily, but the application does not persist raw uploads. Production HTTPS and existing secure session-cookie settings still apply. Administrators should keep original source files securely outside the application; the stored SHA-256 identifies their exact bytes.

The new explicit migration is `20261126_6`, descending from `20261126_53`. It creates three additive tables, indexes, constraints and ownership triggers; it does not import evolving ORM models or change existing stock, prices, sales, movements, users or coverage. Fresh installation replays the complete chain. For an existing Phase 5.3 installation, stop writers, verify the selected database, retain a verified backup, then run from the project directory:

```powershell
..\..\.venv\Scripts\python.exe -m app.backup_db
..\..\.venv\Scripts\python.exe -m app.init_db
..\..\.venv\Scripts\python.exe -m alembic current
..\..\.venv\Scripts\python.exe -m alembic check
```

The expected head is `20261126_6`. These are operator steps; development tests migrate temporary databases only. Upgrade before serving the new code, since sales summaries now query the historical tables. Do not alter an actual `.env` or use `stamp head` instead of migration. Use Alembic rather than `create_all()` to install the ownership triggers: ORM metadata and Alembic's ordinary schema-diff check do not validate those triggers; migrated integration tests exercise them separately. The SQLite backup API includes historical rows, provenance, coverage and triggers; recovery verification tests check those objects too. On failure, stop and retain the database and source file. Re-preview to confirm whether an import committed rather than blindly renaming IDs or deleting batches. For recovery, use the separate-file backup verification procedure above; never overwrite the only copy of newer business records. Downgrades are disabled.

SQLite and the existing Python environment remain required. XLSX/ZIP files, automatic product creation, corrections, multi-source/day reconciliation, background ingestion, pagination/export of complete import history, and shared import rate limiting are outside this phase. Request/row limits bound individual work; deployments should also configure proxy upload/time limits and protect administrator access. No dependencies were added or upgraded.

### Verification and baseline test changes

The complete suite includes preview read-only checks, validation/BOM/limits, deduplication/conflicts, insert/commit rollback, concurrent confirmations and operational races, stock/movement preservation, coverage semantics, forecasting boundaries, authentication/CSRF, token tampering/expiry/session binding, safe rendering, backup recovery and fresh/Phase-5.3 migrations. Gemini is blocked or mocked throughout.

All 177 baseline cases are retained. Expected-head/chain assertions advance to `20261126_6`. The legacy-head fixture now uses the frozen five-table Phase 5.3 schema rather than today's evolving metadata, so it continues to represent an actual pre-import installation. Original data-preservation assertions remain. No baseline tests were removed.

## Phase 7: retrospective demand data pipeline

The additive `app/data_pipeline` package separates snapshot extraction, daily transformation,
source/dataset validation, feature engineering and export. It does not call operational sale,
historical import, inventory movement, forecasting or Gemini paths. No dependencies or migrations
are added; migration head remains `20261126_6`. SQLite extraction uses one explicit read transaction
with `query_only` enabled, and detached source values. No current inventory or current selling
price is treated as historical data. The supported source backend is SQLite only.
This initial implementation loads source tables into memory before selection/aggregation;
large archives will need bounded snapshot extraction in a later phase. It does not create
or migrate a missing source database. Validation failures produce no dataset export.

Run from the project directory, using the existing Python environment:

```powershell
..\..\.venv\Scripts\python.exe -m app.data_pipeline --help
# Select an existing source database with the existing DATABASE_URL configuration.
# Use a NEW output directory whose parent already exists.
..\..\.venv\Scripts\python.exe -m app.data_pipeline --start-date 2026-01-01 --end-date 2026-02-11 --as-of-date 2026-02-12 --sku SP-1001 --output-dir datasets/review-01 --min-complete-days 28
```

Omit `--sku` to select all products. Start/end are inclusive; the as-of date is exclusive
and cannot be in the future. Requested ends at/after as-of are clipped. Ranges are limited
to 3,660 days. Calendar dates follow the existing application's `date.today()` convention
(host local date, with no timezone conversion of stored sale dates). Generation timestamps
are UTC. Use explicit as-of dates for reproducibility.

`daily_demand.csv` contains `product_id`, `sku` (explicitly current metadata), `date`,
`units_sold`, `sales_value`, `transaction_count`, `observed_units_sold`,
`observed_sales_value`, `observed_transaction_count`, `coverage_status`, `data_source`,
and `is_complete_day`. Rows sort by product ID then date. The observation period begins
at the earliest known product creation date, sale or coverage assertion, clipped to the
requested range. Imported history may precede application product creation. Existence
does not establish product availability. Products with no rows still appear in readiness.

Only explicit operational or matching-source historical coverage makes a complete target.
Covered days without transactions are confirmed zero demand. Uncovered sales are `incomplete`:
their diagnostic observed fields remain populated but target quantity/value/count remain null.
Uncovered days without sales are `unknown`, with null targets and diagnostics. CSV nulls
are empty cells; they must never be interpreted as zero. Money aggregates original recorded
prices using Decimal, formatted to two places. No product price substitution occurs.

`demand_features.csv` adds Monday-zero day of week, day of month, month and weekend;
`lag_1/7/14/28`; `rolling_mean_7/14/28`; `rolling_std_7/14/28`; and
`completed_days_7/14/28`. Lags use exact calendar dates and complete demand targets.
Rolling means and sample standard deviations (`ddof=1`) require the entire preceding
calendar window to be complete. Otherwise they remain null. Coverage counts count known
complete days; they do not imply that missing history was available. Up to 28 days before
the requested start are extracted for feature warmup but excluded from exported rows.
All demand features exclude the target day and run independently per product.

`data_quality_report.json` reports products/rows, complete/confirmed-zero/incomplete/unknown
days, missing targets, coverage percentages and validation issues. Source validation rejects
unknown product IDs, invalid dates/quantities/money, missing import batches, overlapping
operational/historical ownership, duplicate coverage and mismatched historical sources.
Dataset validation checks duplicate product/date keys and gaps. Source errors fail generation
before writing any dataset; structured errors are available as `DataQualityError.errors`.
The CLI emits a safe generic failure without credentials. Missing coverage and records
at/after as-of are warnings, with the latter excluded. Source checks cover selected products'
records even outside the requested range; corrupted out-of-range history is not silently ignored.
Undecodable database values also abort extraction without repair.

Per-product readiness includes observed date bounds, completed-day and missing-target counts,
coverage percentage, available non-null lag/rolling feature counts and an explicit configurable
minimum complete-day threshold (`--min-complete-days`, default 28). This threshold is a data
availability screen, not a universal training minimum. Actual ML readiness is not assessed;
model-specific span, seasonality, missingness and evaluation requirements remain future work.

`dataset_metadata.json` includes schema version, UTC generation timestamp, requested/effective
date bounds, as-of date, selection, feature/coverage rules, row counts, SHA-256 of each CSV,
and SHA-256 of the daily CSV bytes followed by the feature CSV bytes. Equivalent source values
and parameters yield identical CSV/report contents; only generation time varies in metadata.
Current SKU changes legitimately change dataset contents. Reports intentionally omit user,
administrator, session, credential, filename and external transaction identity data.

These exports are **retrospective**, not fully point-in-time-safe backtesting datasets.
Operational `created_at`, import batch/row timestamps and coverage `marked_at` exist, but there
is no complete revision history, historical SKU mapping, or guaranteed timestamped availability
contract. Coverage verified later may therefore appear on earlier dates. As-of bounds sale
dates; it does not reconstruct historical knowledge. Tests establish temporal isolation of
demand feature arithmetic, not leakage-free historical information availability. Phase 7 does
not train models; Phase 8 below adds retrospective statistical evaluation. Sales also cannot
establish unconstrained demand during stockouts.

Exports require a new directory, reject parent traversal and existing symlink/junction paths,
and reserve the destination with atomic directory creation. There is no overwrite option.
Use a trusted local parent directory with appropriate OS permissions; concurrent hostile path
replacement is outside this local command's guarantees. I/O failure may leave a partial new
directory; retain it for diagnosis and retry with a different destination. Formula-like CSV
text is prefixed with an apostrophe for spreadsheet safety; metadata records this encoding.
Only fixed export filenames are used. Generated `datasets/` and test scratch paths are ignored
by Git; exports elsewhere require equivalent local ignore/access controls.

For a safe, reproducible synthetic example (never reads the business database):

```powershell
New-Item -ItemType Directory -Path datasets -Force
..\..\.venv\Scripts\python.exe -m app.data_pipeline.example --output-dir datasets/phase7-example
```

This creates a temporary SQLite database with 42 calendar days, verifies 41 complete days,
six zero-sale days, one unknown day and a valid trailing 28-day feature, and exports the four
files before disposing of the temporary database. Inspect the unknown January 11 target
and empty rolling fields for windows containing that day. Repeating with a fresh output
directory produces identical CSV bytes. The example uses ORM metadata only, since it tests
dataset generation rather than migration ownership triggers; Phase 6 tests cover those triggers.

The pipeline tests use synthetic temporary databases and retain all baseline assertions.
They cover source extraction/ownership, missingness, decimal aggregation, date boundaries,
warmup, calendar lags/windows/sample standard deviations, product isolation, target/future
leakage, quality/readiness, empty exports, checksums, deterministic contents, safe paths
and unchanged source snapshots. No baseline test assertion changes are required.

## Phase 8: retrospective forecast backtesting

`app/backtesting` evaluates statistical forecasting baselines before any machine learning
training. `validation.py` loads Phase 7 exports; `baselines.py` implements pure forecasts;
`evaluation.py` runs chronological evaluation; `metrics.py` computes accuracy; `reporting.py`
writes deterministic reports. `__main__.py` is the offline CLI and `example.py` verifies an
isolated synthetic workflow. Normal CLI execution imports neither application database/config
modules nor Gemini. No dependency, migration, application forecast, inventory, sale or import
behavior changes are required. This phase does not train ML models.

### Dataset requirements

Input is a Phase 7 schema `1.0` export directory containing `daily_demand.csv`,
`demand_features.csv` and `dataset_metadata.json`. The quality report can remain alongside
these files but is not a forecasting input. The loader checks each CSV SHA-256, the combined
dataset SHA-256, exact schema columns, metadata row counts, requested/effective dates,
exclusive as-of bounds, product selection, ordering, product/date uniqueness and calendar
continuity within each product's observation period. It checks complete/unknown/incomplete
semantics, nonnegative integer targets/counts, decimal money, current SKU consistency, valid
sources and diagnostic/target consistency. Feature CSV canonical fields must match the daily
CSV; numeric feature cells must be finite. Engineered feature values are not used as predictors
and are not recomputed by this loader. Checksums detect corruption, not authenticity: use
trusted exports because an attacker could replace both data and hashes.

Confirmed zero targets remain zero. Unknown/incomplete targets stay null; observed diagnostic
sales never become targets. Metadata is whitelisted before reporting; unrelated JSON fields
are not propagated. Only fixed filenames are read, never filenames supplied by metadata.
Phase 7's spreadsheet-safe SKU representation is retained; `--sku` accepts the original SKU
and applies the same encoding when matching. The Phase 7 export must include at least the
desired historical warmup before evaluation starts: only daily rows actually exported can
be used as history, even if engineered features were calculated with additional warmup.

### Baselines and origin semantics

| Method | Origin-time observation requirement | Multi-day prediction |
| --- | --- | --- |
| `stockpilot` | At least 7 verified days in preceding 28 calendar days | Fixed mean of those verified targets |
| `naive` | Immediately preceding calendar day verified | Repeat that day's demand |
| `seasonal_naive` | Required seasonal slots in preceding 7 calendar days verified | Repeat the preceding 7-day pattern |
| `moving_average_7` | All preceding 7 calendar days verified | Repeat the window mean |
| `moving_average_14` | All preceding 14 calendar days verified | Repeat the window mean |
| `moving_average_28` | All preceding 28 calendar days verified | Repeat the window mean |

The StockPilot method reproduces the existing `demand_forecast_history` daily-rate calculation,
including verified zeros, the inclusive 28-day lookback and the seven-complete-day threshold.
Parity tests compare it with that service using both historical and operational synthetic
records. The strict moving averages require every calendar day, unlike StockPilot's
coverage-aware average. Forecast evaluation preserves fractional daily predictions and their
sums; it does not apply the application's display/reorder whole-unit ceiling.

At origin T, only targets dated before T are used. Horizon H predicts T through T+H-1,
inclusive. Every prediction in that window is generated at T; actuals within the window
never update its naive, seasonal or mean forecasts. A missing required observation makes
the forecast unavailable rather than imputing zero. For seasonal naive, any missing seasonal
slot required by that horizon makes the entire path unavailable. Products have separate
history maps. Target-day coverage is used solely for scoring eligibility, never as a predictor.

Origins run from evaluation start through evaluation end, inclusive, every `--origin-step`
days. `--origins` supplies an explicit distinct origin list within that range and overrides
the regular schedule; both the option and actual explicit list are recorded in metadata.
Default horizons are 1, 7 and 30 days; supported horizons are 1–366 days. Ranges are limited
to 3,660 calendar days. Individual verified daily actuals can be scored in a partial horizon.
Cumulative actual demand exists only when the entire window is verified. Predictions after
evaluation end are retained with null actuals, even if the dataset contains later dates.
Their daily/cumulative status explains the boundary. No missing actual is fabricated.

Calendar dates retain Phase 7's existing application convention: stored event dates without
timezone conversion. Evaluation uses explicit dates, independent of the host's current date.
Report generation timestamps are UTC. Calculations use a fixed 28-digit Decimal context,
without quantizing or rounding intermediate predictions to whole units or cents. Repeating
fractions and square roots necessarily have finite numeric precision.

### Metrics and fair comparison

For eligible `(actual, predicted)` pairs, MAE is mean absolute error; RMSE is the square root
of mean squared error; WAPE is `100 * sum(abs(predicted-actual)) / sum(abs(actual))`;
mean bias is `mean(predicted-actual)`; percentage bias is
`100 * sum(predicted-actual) / sum(actual)`. Positive bias means overforecasting. Confirmed
zeros remain eligible. Empty groups yield null metrics; WAPE and percentage bias are null
when actual totals are zero. Non-finite/negative demand and forecast values are rejected.

Metrics are separate for daily and cumulative accuracy, method, horizon and product, with
overall rows pooling products at each horizon. Overall metrics are computed from pooled
pairs, not averages of product metrics. There is no pooling of daily and cumulative errors
or of different horizons. `method_specific` metrics use each method's eligible pairs and
can have different samples. `common_support` requires every selected method to be eligible
on the identical product, origin, horizon and (for daily scoring) target date. Cumulative
common support requires the same fully verified windows. Daily common support may therefore
contain scored days whose full horizon is incomplete.

Every metric row reports forecast availability, actual availability, eligible/skipped counts
and sample count. Detailed records and metadata expose missing-observation reasons.
`--min-comparison-samples` defaults to 30, is configurable, and is only a descriptive sample
screen. `model_comparison.json` lists lowest-MAE methods only when that common-support count
meets the threshold; otherwise it reports insufficient common support, including empty samples.
Ties remain ties. It does not select a production-best model or claim statistical significance.
Selecting fewer methods changes the common-support intersection and must be disclosed when
comparing reports. Reported counts are scoring pairs/windows, not independent observations:
overlapping origins and horizons reuse demand dates and can weight them repeatedly.

All evaluations are **retrospective**. Event-date leakage is prevented by strictly preceding
inputs, origin-frozen forecasting and product isolation. Historical imports and completeness
declarations may have occurred after a simulated origin; Phase 7 lacks complete revision and
information-availability history. These results do not establish genuine historical
point-in-time performance or future production accuracy. There is no random splitting,
fitted global preprocessing, inventory reconstruction or statistical significance testing.

### CLI and output files

From the project directory, choose a NEW output directory with an existing trusted parent:

```powershell
..\..\.venv\Scripts\python.exe -m app.backtesting --help
New-Item -ItemType Directory -Path backtests -Force
..\..\.venv\Scripts\python.exe -m app.backtesting --input-dir datasets/review-01 --output-dir backtests/review-01 --start-date 2026-02-01 --end-date 2026-02-11 --horizons 1 7 30 --origin-step 1 --min-comparison-samples 30
# Optional subset / explicit origins:
..\..\.venv\Scripts\python.exe -m app.backtesting --input-dir datasets/review-01 --output-dir backtests/review-subset --start-date 2026-02-01 --end-date 2026-02-11 --sku SP-1001 --methods stockpilot naive --horizons 1 7 --origins 2026-02-01 2026-02-04
```

No actual business database, Gemini key or external API is required. Invalid parameters,
corruption and incompatible datasets fail with an error and nonzero exit status.

| Output | Contents |
| --- | --- |
| `forecast_predictions.csv` | Product/SKU, origin, target date, method/horizon, daily prediction/actual, errors, availability, eligibility, status, reason and common-support flag |
| `horizon_predictions.csv` | Product/origin/method/horizon, cumulative prediction/actual, verified-day count, coverage fraction, errors and eligibility |
| `forecast_metrics.csv` | Overall per-method/horizon daily and cumulative metrics, on method-specific and common support |
| `product_metrics.csv` | The same metrics and counts for each product |
| `model_comparison.json` | Common-support counts, thresholds and descriptive comparison metrics |
| `backtest_metadata.json` | Input checksum/schema/classification, backtest schema, parameters, requirements, counts, definitions, availability, limitations and output hashes |

Prediction rows sort by product, origin, horizon, canonical method order and target date.
Equivalent inputs and parameters produce identical report bytes except the UTC metadata
generation timestamp. Metadata contains SHA-256 for the other five files; it has no recursive
self-checksum. JSON Decimals are full-precision strings; CSV nulls are empty cells, not zeros.
Formula-like text receives the same apostrophe prefix used by Phase 7; numeric negative bias
remains numeric. No credentials, administrator/session information or unrelated database
fields are exported.

Output directories are reserved with atomic creation and existing destinations are never
overwritten. Parent traversal and existing symlink/junction paths are rejected. Use trusted
parent directories and appropriate OS permissions; hostile concurrent path replacement is
not addressed. An I/O failure can leave a partial new directory: retry with a fresh path.
Generated `backtests/` and test scratch directories are Git-ignored. Other destinations need
equivalent access controls and ignore rules. Evaluation currently holds files, forecast rows
and metrics in memory; large product/origin/horizon grids will need bounded processing.

### Synthetic verification workflow

```powershell
..\..\.venv\Scripts\python.exe -m app.backtesting.example --help
..\..\.venv\Scripts\python.exe -m app.backtesting.example --output-dir backtests/phase8-example
```

This writes a compatible synthetic Phase 7 export under `dataset/` and reports under `reports/`.
It opens no database. Five products cover constant demand, increasing demand, a weekly pattern
including confirmed zeros, unknown/incomplete days and short history. The span is 140 days;
evaluation runs March 2 through May 20, 2026, every seven days, for horizons 1/7/30, with an
explicit comparison threshold of five. It verifies selected predictions, cumulative totals,
metric calculations, missingness, forecast availability, common-support equality, report
checksums and reproducibility through a second temporary report directory.

Known synthetic checks at the first origin: constant demand forecasts are 10; increasing
demand is actually 61, naive predicts 60, and MA7 predicts 57. Seven-day trend actual totals
448 versus naive 420. Seasonal naive exactly reproduces the weekly synthetic pattern.
The following one-day trend comparison uses the same 12 origins for every method:

| Method | Common samples | MAE | Mean bias |
| --- | ---: | ---: | ---: |
| StockPilot | 12 | 14.5 | -14.5 |
| Naive | 12 | 1 | -1 |
| Seasonal naive | 12 | 7 | -7 |
| MA7 | 12 | 4 | -4 |
| MA14 | 12 | 7.5 | -7.5 |
| MA28 | 12 | 14.5 | -14.5 |

These constructed patterns are verification fixtures, not evidence that one method is best
for actual business products. For manual inspection, review null actuals on unknown/boundary
dates, compare common-support counts, and recompute a file hash against `backtest_metadata.json`.

Focused tests cover input integrity/semantics, baseline parity, all methods, origin/horizon
boundaries, frozen forecasts, leakage, metrics, support fairness, CLI failures, safety,
deterministic reports and the synthetic workflow. All existing assertions are retained.
The existing Phase 7 real-symlink test may skip on Windows without symlink privileges;
the Phase 8 link guard also has a privilege-independent mocked-path test. The existing
Starlette/httpx deprecation warning is unrelated and no dependencies are changed to suppress it.

## Phase 5.1 verification

The suite sets test-only configuration before importing the application. Existing workflow tests use temporary SQLite databases, configuration tests use temporary `.env` files, and fresh-process entry-point tests run initialization, administrator creation, sample seeding and backup only against explicit temporary databases. Gemini client creation is blocked in tests; assistant responses remain mocked. No live Gemini request is needed.

Run the complete suite from the project directory using the repository-root interpreter:

```powershell
..\..\.venv\Scripts\python.exe -m pytest
```

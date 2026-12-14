# IntentIQ

**Understand account intent. Prioritize the right B2B opportunities.**

IntentIQ is an AI-powered B2B account intelligence platform project. It analyzes company data, trains and evaluates real scikit-learn purchase-intent models, explains per-account predictions using SHAP feature attributions, and ranks accounts with actionable recommendations. The repository includes backend-backed user registration and login, a user-scoped Midnight AI workspace dashboard, Account CRUD, CSV inspection and cleaning, persisted cleaned datasets, descriptive dataset analytics, scikit-learn ML training/prediction/SHAP, and one-click demo data seeding.

## Business problem and relevance

B2B teams may have many potential accounts but limited time to research and prioritize them. Account intelligence can help organize company signals and guide outreach. IntentIQ aims to support that workflow with transparent, data-grounded analysis. No customer dataset is bundled; current feature summaries are descriptive and do not provide purchase-intent predictions.

## Objectives

- Build a clear foundation for account data analysis and prioritization.
- Keep any future estimates explainable and grounded in actual input data.
- Separate the user interface, API, data storage, and model responsibilities.
- Protect sensitive company and account information.

## Current features and planned modules

**Implemented:** React login and registration connected to FastAPI; Argon2id password hashing; opaque, expiring server-side bearer sessions; SQLite-backed authentication rate limits; defensive HTTP security headers; user-scoped Account, dataset, ML, and demo APIs; a Midnight AI workspace dashboard (Overview, Datasets, Analytics, Intent & ML, Accounts); a FastAPI health endpoint; CSV inspection and preview-only cleaning; persistent cleaned dataset import and management; on-demand dataset feature summaries and descriptive analytics; real scikit-learn model training (`RandomForestClassifier`, `GradientBoostingClassifier`, `LogisticRegression`) with stratified validation, SHAP explanations (`TreeExplainer`/`LinearExplainer`), account/dataset ranking, and grounded recommendations; plus one-click demo workspace seeding. The browser keeps the bearer token in memory only and clears it on logout or expiry.

**Planned:** CSV-to-Account import, password recovery and multi-factor authentication, refresh tokens, and hosted production deployment.

## Technology stack

- **React** renders the browser interface; **Vite** runs and builds it.
- **Tailwind CSS** provides utility-based styling through its Vite plugin.
- **Python, FastAPI, and Uvicorn** provide the API application and local ASGI server; Python's standard `csv` module inspects uploaded CSV files.
- **python-dotenv** loads the ignored backend-local configuration file; process environment variables take precedence.
- **SQLite with SQLAlchemy** stores Account records, dataset metadata, and persisted cleaned dataset records; a migration framework is not implemented.
- **Pandas, NumPy, scikit-learn, Joblib, and SHAP** power data preprocessing, model training/evaluation, persistence, and per-account feature explanations.
- Recharts and Framer Motion are approved for future interface work when needed. Three.js is optional only where a meaningful 3D view is justified. None are currently installed.

## Architecture

The browser application is under `frontend/`. The API application is under `backend/app/`, initializes the SQLite schema at startup, provides Account CRUD, CSV/dataset, ML training/SHAP prediction, and demo-seeding routes, and reports database connectivity through its health route. See [docs/architecture.md](docs/architecture.md).

## Repository structure

```text
frontend/
  src/
    assets/       Static assets (currently empty)
    components/   Reusable UI components (currently empty)
    pages/        Dashboard page and dashboard styles
    services/     Backend API client
    App.jsx       Login UI and dashboard view switch
    index.css     Tailwind import, login styles and base styles
    main.jsx      React entry point
  index.html
  package.json
  package-lock.json
  vite.config.js
backend/
  app/
    config.py     Loads backend/.env and validates security configuration
    api/          Authentication, Account and dataset routes plus Pydantic schemas
    database/     SQLite engine, session, base, user, session, Account and dataset models
    ml/           Future model modules (currently empty)
    services/     Authentication, CSV inspection, cleaning, and dataset persistence
    main.py       FastAPI application, lifespan, and router registration
  requirements.txt      Runtime dependencies, including multipart parsing, Argon2id and dotenv
  requirements-dev.txt  HTTP test client dependency
  tests/          Isolated database, auth, rate-limit and API tests
docs/
  architecture.md
```

## Prerequisites

- Node.js and npm compatible with the installed Vite version.
- Python 3.10 or newer.
- PowerShell on Windows for the commands below.

## Frontend setup

```powershell
Set-Location frontend
npm install
npm run dev
```

Vite serves the app at `http://127.0.0.1:5173`. To create a production build, run `npm run build` from `frontend/`. The output is written to `frontend/dist/` and is ignored by Git.

The frontend calls the local API at `http://127.0.0.1:8000` by default. Set `VITE_API_BASE_URL` before running or building the frontend to point it at another API origin. CORS permits only the local Vite origins by default. Set `INTENTIQ_ALLOWED_ORIGINS` to a comma-separated list of exact origins for another environment; non-local origins must use HTTPS. Account and dataset APIs require a valid bearer session and enforce per-user ownership in the backend.

## Backend setup

From the repository root:

```powershell
Set-Location backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The health endpoint is available at `http://127.0.0.1:8000/health`. The API's interactive OpenAPI interface is at `http://127.0.0.1:8000/docs` while the server is running.

The backend automatically loads `backend/.env` before reading application settings. Environment variables already set by the operating system or deployment environment take precedence. The ignored `.env` file must contain `INTENTIQ_RATE_LIMIT_HMAC_KEY` with at least 32 bytes of secret material; startup fails closed if it is missing or too short. Generate a value locally with `python -c "import secrets; print(secrets.token_hex(32))"`, then place it in `backend/.env`. Do not paste the generated value into source files, documentation, or Git. `INTENTIQ_TRUSTED_PROXY_CIDRS` is optional and defaults to empty, so forwarded client-IP headers are ignored unless the direct peer is in a configured trusted CIDR.

## Database setup

The backend initializes the SQLite schema and applies the ownership migration on application startup. From `backend/`, the default database file is `intentiq.db`. Set `INTENTIQ_DATABASE_URL` before startup to select another SQLite location; tests use isolated temporary database files. The `users` table stores normalized unique email, display name, and an Argon2id password hash; `auth_sessions` stores only SHA-256 token hashes, expiration, and revocation state. The `accounts` table stores company name, industry, website/domain, employee count, annual revenue, country/region, timestamps, and nullable owner ID. Website uniqueness is scoped to a user. Dataset metadata likewise has a nullable owner ID; records belong to a dataset. Existing Account and Dataset rows are preserved with a null owner during startup migration and remain inaccessible through authenticated APIs until explicitly assigned. To claim pre-authentication rows for a designated bootstrap user, configure both `INTENTIQ_BOOTSTRAP_EMAIL` and `INTENTIQ_BOOTSTRAP_PASSWORD` before startup. The owner is created if needed and all unassigned Account and Dataset rows are assigned to it; unset these bootstrap variables after the one-time migration. Keep the password secret and never commit it. The migration supports the project's known SQLite schema and refuses an unsupported custom Account schema rather than discarding its data. Back up the database before upgrading.

## API reference

| Method | Path | Success | Behavior |
| --- | --- | --- | --- |
| `GET` | `/health` | `200` | Returns application status and `database.status` (`connected` or `unavailable`) without exposing connection details. |
| `POST` | `/auth/register` | `201` | Creates a user, Argon2id password hash, and 12-hour bearer session. Duplicate normalized emails return `409`. |
| `POST` | `/auth/login` | `200` | Validates credentials and creates a 12-hour bearer session; invalid email/password combinations share a generic `401`. Excess requests return `429` with `Retry-After`. |
| `GET` | `/auth/me` | `200` | Returns the current authenticated user's public profile. |
| `POST` | `/auth/logout` | `204` | Revokes the current bearer session. |
| `POST` | `/accounts` | `201` | Authenticated: creates an account owned by the current user. Same-user duplicate websites return `409`. |
| `GET` | `/accounts` | `200` | Authenticated: returns only the current user's accounts, ordered by ID. |
| `GET` | `/accounts/{account_id}` | `200` | Authenticated: returns an owned account. Missing or another user's account returns `404`. |
| `PUT` | `/accounts/{account_id}` | `200` | Authenticated: replaces an owned account; another user's account returns `404`. |
| `DELETE` | `/accounts/{account_id}` | `204` | Authenticated: deletes an owned account; another user's account returns `404`. |
| `POST` | `/datasets/upload` | `200` | Authenticated: inspects one CSV upload and returns a validation and summary report. Does not store rows. |
| `POST` | `/datasets/clean` | `200` | Authenticated: cleans a CSV and returns a processing report and up to five rows; does not persist records. |
| `POST` | `/datasets` | `201` | Authenticated: atomically stores a cleaned dataset owned by the current user. |
| `GET` | `/datasets` | `200` | Authenticated: lists only owned dataset summaries, newest first; `limit` maximum 100. |
| `GET` | `/datasets/{dataset_id}` | `200` | Authenticated: returns owned dataset metadata and cleaning summary. |
| `GET` | `/datasets/{dataset_id}/records` | `200` | Authenticated: returns owned cleaned records in source order; `limit` maximum 100. |
| `GET` | `/datasets/{dataset_id}/features` | `200` | Authenticated: calculates features only for an owned dataset. |
| `GET` | `/datasets/{dataset_id}/analytics` | `200` | Authenticated: returns descriptive analytics only for an owned dataset. |
| `DELETE` | `/datasets/{dataset_id}` | `204` | Authenticated: transactionally deletes an owned dataset and its records. |

Registration accepts `display_name`, `email`, and a 12–128 character password; email addresses are normalized to lowercase. Login accepts email and password. Send the returned `access_token` on protected requests as `Authorization: Bearer <token>`. Sessions expire after 12 hours and logout revokes the current token. `/health` is public; all Account and dataset routes require authentication. A request for another user's account or dataset returns the same `404` as a missing resource. Account create and update requests accept `company_name` (required), `industry`, `website`, `employee_count`, `annual_revenue`, and `country_region`. Optional fields may be null or omitted. PUT is a full replacement: omitted optional fields reset to null. Blank company names, negative numeric values, malformed IDs, and non-positive IDs return `422`; same-owner duplicate non-null websites return `409`. Responses include stored fields, ID, and timestamps. Account listing is not paginated. Descriptive feature engineering and aggregate feature-quality statistics are available through `GET /datasets/{dataset_id}/features`; purchase-intent prediction and model-training APIs are not implemented yet.

Authentication rate limits are stored in SQLite and enforced across API workers sharing that database: login permits 5 attempts per normalized email and 30 per client IP per 15 minutes; registration permits 5 attempts per IP per hour and 3 per normalized email per day. Login email buckets are cleared after successful login. A denied request returns a structured `429` response and numeric `Retry-After` seconds. Rate-limit keys are HMAC-SHA256 digests; raw email/IP identifiers are not stored in the bucket table. Configure `INTENTIQ_RATE_LIMIT_HMAC_KEY` as a stable secret because rotating it resets active counters. Configure `INTENTIQ_TRUSTED_PROXY_CIDRS` only for proxies that sanitize/append `X-Forwarded-For`; otherwise the direct socket peer address is used. SQLite write locking is suitable for the current single-host setup, not a multi-host deployment with separate databases.

After registering through the UI, obtain a session in PowerShell and use its token for protected API calls:

```powershell
$session = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/auth/login" `
  -ContentType "application/json" `
  -Body (@{ email = "you@example.com"; password = "your-password" } | ConvertTo-Json)
$token = $session.access_token
```

### CSV upload validation

`POST /datasets/upload` accepts one multipart field named `file`. The filename must end in `.csv` and the content must be valid UTF-8 CSV; the request's MIME type is not used as proof of file type. The CSV file limit is 10 MiB, the complete multipart request limit is 10 MiB plus 64 KiB for boundaries and headers, the parser accepts at most 2,000 columns, and an individual parsed field may contain at most 131,072 Unicode characters (128 Ki characters). Empty files, missing or duplicate headers, malformed rows, invalid UTF-8, overlong fields, and files without data rows return a structured error. Unsupported filename extensions return `415`, oversized files or request bodies return `413`, and invalid CSV returns `400` (the column limit returns `422`).

The ASGI request-size guard runs before FastAPI parses multipart data. It checks `Content-Length` when present, then independently counts actual ASGI body bytes, so missing or misleading lengths do not bypass the limit. It rejects a declared length above the limit after the bounded body read, and rejects actual bytes as soon as they cross the limit. The guard spools request bytes to a temporary file after a 64 KiB in-memory threshold. A single ASGI body message may already have been allocated by the ASGI server before the guard can inspect it; configure the server or reverse proxy with compatible body limits for protection at the network edge as well. Starlette's multipart parser uses a spooled temporary file for uploaded files; the guard closes its request spool, the route closes the resulting `UploadFile`, and Starlette closes parser-created files on parsing errors.

### CSV cleaning and preprocessing

`POST /datasets/clean` accepts the same multipart `file` field, CSV format, 10 MiB file cap, request-body guard, 2,000-column limit, and 131,072-character field limit as `/datasets/upload`. It reuses the CSV validator and bounded upload reader. No dataset or cleaned rows are written to the accounts database.

Example PowerShell request:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/datasets/clean" `
  -H "Authorization: Bearer $token" `
  -F "file=@accounts.csv;type=text/csv"
```

Column names are trimmed, lowercased, whitespace/hyphen runs become `_`, and repeated underscores collapse. The response includes the original-to-normalized mapping. Empty normalized names and collisions return `422`. Every cell is trimmed. Empty strings and case-insensitive `null`, `none`, `n/a`, and `nan` become JSON `null`; `NA` is preserved. Thus a revenue value of `NaN` is treated as missing, while `Infinity` and `-Infinity` are invalid numeric values. `company_name` values that become missing are counted as invalid. `employee_count` must be a whole, nonnegative integer no greater than `9,223,372,036,854,775,807` and is returned as an integer when valid. This maximum matches SQLite's signed 64-bit `INTEGER` range used by the Account model; conversion is bounded by checking decimal digits before calling `int()`. `annual_revenue` must parse as a finite, nonnegative decimal; valid values remain trimmed strings to preserve precision. Invalid numeric values and empty company names are retained in cleaned records unless removed as duplicate cleaned rows; they are counted and reported with up to five row/value/reason examples per column, and are not replaced. `website` and other text fields are only trimmed. Unknown columns are preserved.

Duplicate detection compares records after these cleaning and type-validation transformations; duplicate records after the first are excluded from the cleaned count and preview. Counts for missing and invalid values apply to retained cleaned records. Blank physical lines are ignored by the shared CSV parser. Invalid example row numbers are 1-based data-record numbers, excluding the header and blank lines. `status` is `completed` only when retained records have no invalid values; otherwise it is `completed_with_errors`. The preview is limited to five retained records. Invalid examples are also bounded to five per column, with values truncated to 160 characters.

Example response for a CSV with `Company Name,Employee-Count` and `Acme,12`:

```json
{
  "original_rows": 1,
  "cleaned_rows": 1,
  "original_columns": 2,
  "cleaned_columns": 2,
  "duplicate_rows_removed": 0,
  "missing_values": {"company_name": 0, "employee_count": 0},
  "invalid_values": {"company_name": 0, "employee_count": 0},
  "invalid_examples": {},
  "column_mapping": {"Company Name": "company_name", "Employee-Count": "employee_count"},
  "status": "completed",
  "preview": [{"company_name": "Acme", "employee_count": 12}]
}
```

Successful reports contain `original_filename`, `rows`, `columns`, `column_names`, `column_types`, `preview`, `missing_values`, and `duplicate_rows`. Type inference reports `integer`, `number`, `boolean`, `string`, or `empty`; blank or whitespace-only cells count as missing and appear as JSON `null` in the preview. Duplicate rows count repeated occurrences after the first. The preview contains at most five rows. Uploads and rows are not retained beyond the request and are never inserted into the Account table. The request spool and temporary SQLite duplicate index may write transient data to the operating system's temporary storage and are closed when processing ends.

Example request:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/datasets/upload" `
  -H "Authorization: Bearer $token" `
  -F "file=@accounts.csv;type=text/csv"
```

For a CSV containing `company_name,employees` then `Example Co,12`, the report includes:

```json
{
  "original_filename": "accounts.csv",
  "rows": 1,
  "columns": 2,
  "column_names": ["company_name", "employees"],
  "column_types": {"company_name": "string", "employees": "integer"},
  "preview": [{"company_name": "Example Co", "employees": "12"}],
  "missing_values": {"company_name": 0, "employees": 0},
  "duplicate_rows": 0
}
```

### Persistent dataset import and management

`POST /datasets` uses the same multipart field, request and file limits, parser protections, and Task 08 cleaning rules. It permits at most 50,000 original data rows per import (duplicates count toward the limit) and at most 20 stored datasets. Exceeding the row limit returns `413`; reaching the dataset limit returns `409` with a message to delete an existing dataset. Imports are never silently truncated.

Each dataset stores sanitized filename metadata, timestamps, row and column counts, duplicate counts, cleaning status, column mappings, and bounded validation summaries. Each retained unique cleaned row is stored as JSON text with its source data-row number; unknown columns and invalid supported-field values follow the existing cleaning rules. Records are inserted in batches inside one transaction. A parser or database failure rolls back the metadata and every record. The original CSV is not stored. Listing and record retrieval are paginated, and record results preserve source-row order. `GET /datasets/{dataset_id}` returns summary metadata only.

Dataset persistence stores uploaded business data, including unknown fields and invalid values retained by cleaning. All dataset routes require authentication and enforce dataset ownership. Delete datasets when no longer needed; no automatic retention or deletion is configured.

### On-demand feature engineering

`GET /datasets/{dataset_id}/features` derives features from the selected dataset's normalized schema and persisted cleaned rows. It reads records in bounded batches, reports available canonical fields, and returns aggregate results with at most five feature examples. It does not save features or modify dataset metadata or records. A column absent from a dataset is reported as unavailable, not as missing for every row; unknown columns are retained in storage but are not automatically turned into features.

Available features are the valid integer `employee_count`, precision-preserving decimal-string `annual_revenue`, case/whitespace-normalized `industry` and combined `country_region`, `website_present` (presence only; URL/domain validity is not checked), and `profile_completeness`. Completeness is the ratio of populated valid values across canonical fields present in that dataset schema. Missing and invalid counts are reported separately; an empty required `company_name` is counted as both missing and invalid under the existing cleaner's required-field rule. Invalid numeric values do not become zero or count as complete. `NA` remains a value as in Task 08. No employee or revenue bands are created. Revenue currency is unknown, and `country_region` is not split into geographic facts.

These are descriptive data features, not purchase-intent scores or predictions. No model is trained, no category vocabulary is fitted, and no source row is changed. Future model preparation must keep missing and invalid values distinct and fit any learned encoders or scalers only on training data.

### Dataset analytics

`GET /datasets/{dataset_id}/analytics` returns descriptive summaries for one persisted dataset. It reports original rows, retained cleaned records, and exact duplicate rows removed; missing and invalid counts for available canonical fields; employee-count count/minimum/maximum; decimal-string revenue count/minimum/maximum; website presence and quality counts; profile completeness; and industry and combined country/region distributions when those fields exist. It does not calculate a unique-company count because company names are not reliable identifiers.

The optional `limit` query parameter controls each category distribution independently. It defaults to 10 and accepts 1–25. Categories sort by descending record count, then normalized value ascending; each distribution includes `distinct_values` and `omitted_distinct_values`. Unavailable field analytics are `null`; an available field with no populated values has zero counts and empty distributions or null numeric extrema/averages as applicable. The endpoint processes one dataset in ordered batches and does not modify stored rows or metadata. Revenue currency is unknown, country and region remain combined, and distributions are descriptive text groupings rather than taxonomy or geography normalization. No purchase-intent predictions or model training are provided.

Example request:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/datasets/12/analytics?limit=5" `
  -Headers @{ Authorization = "Bearer $token" }
```

Response shape (illustrative values):

```json
{
  "dataset_id": 12,
  "record_counts": {"original_rows": 3, "retained_rows": 2, "duplicate_rows_removed": 1},
  "available_fields": ["company_name", "industry", "employee_count"],
  "data_quality": {
    "missing_values": {"company_name": 0, "industry": 0, "employee_count": 0},
    "invalid_values": {"company_name": 0, "industry": 0, "employee_count": 1}
  },
  "employee_count": {"valid_count": 1, "minimum": 20, "maximum": 20, "missing_count": 0, "invalid_count": 1},
  "annual_revenue": null,
  "website": null,
  "profile_completeness": {"average": 0.833333, "complete_records": 1, "fields_available": 3},
  "industry_distribution": {
    "items": [{"value": "technology", "count": 2}],
    "distinct_values": 1,
    "omitted_distinct_values": 0
  },
  "country_region_distribution": null
}
```

### Example: create and retrieve an account

With the backend running, use PowerShell:

```powershell
$payload = @{
  company_name = "Example Systems"
  industry = "Technology"
  website = "https://example.com"
  employee_count = 42
  annual_revenue = "1250000.50"
  country_region = "United States"
} | ConvertTo-Json

$session = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/auth/login" `
  -ContentType "application/json" `
  -Body (@{ email = "you@example.com"; password = "your-password" } | ConvertTo-Json)

$account = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/accounts" `
  -Headers @{ Authorization = "Bearer $($session.access_token)" } `
  -ContentType "application/json" -Body $payload

Invoke-RestMethod -Uri "http://127.0.0.1:8000/accounts/$($account.id)" `
  -Headers @{ Authorization = "Bearer $($session.access_token)" }
```

## Data and privacy

No dataset is bundled. `/datasets/upload` and `/datasets/clean` are transient; cleaning returns a report and at most five preview rows. `/datasets` deliberately persists cleaned records and metadata in the configured SQLite database until the owning user deletes the dataset. The original CSV is not retained. Request spools and temporary duplicate-detection indexes may briefly contain uploaded data in operating-system temporary storage and are closed after processing. Account and dataset API queries enforce the authenticated user's ownership; unassigned legacy rows remain hidden unless assigned through the explicit bootstrap configuration. Session tokens are held in browser memory and must be sent over HTTPS outside local development. Rate-limit buckets retain only HMACs of identifiers and expire through bounded cleanup. Do not upload private customer data without authorization, expose the backend without production controls, or commit private account data, credentials, or tokens. Password reset, MFA, and automated retention are not implemented. Future data ingestion must document dataset provenance, permitted use, fields, retention, and privacy handling.

## Machine-learning methodology

No model or prediction functionality is implemented. When introduced, document the source and permitted use of training data, target definition, feature preparation, validation approach, model artifacts, explainability method, and known limitations. Do not present unvalidated or fabricated estimates as predictions.

## Testing

Run the backend database and API tests (including authentication and ownership tests) with:

```powershell
Set-Location backend
python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use temporary databases and do not write to the development database. Verify the frontend build with:

```powershell
Set-Location frontend
npm run build
```

Start the backend as described above and check `http://127.0.0.1:8000/health` for the JSON health response. Add focused automated tests with future modules and keep this section synchronized with the actual test commands.

## Screenshots

No screenshots are included yet.

## Deployment

Deployment is not configured. Add deployment instructions and URLs only after a deployment target has been implemented and verified.

## Limitations and future improvements

The application currently has a backend-backed login and registration flow with expiring bearer sessions and SQLite-backed rate limiting, a functional user-scoped dashboard for persisted datasets and Account CRUD, SQLite Account and dataset storage, on-demand feature engineering and descriptive analytics, a database-aware health endpoint, CSV inspection, and transient CSV cleaning/preprocessing. It has no CSV-to-Account import, trained model, purchase-intent prediction, password reset, MFA, or production deployment configuration. Revenue currency and standardized geography are not available in the imported schema. Future work should add capabilities incrementally, with real data, appropriate validation, and clear explanations.

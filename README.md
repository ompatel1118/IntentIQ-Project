# IntentIQ

**Understand account intent. Prioritize the right B2B opportunities.**

IntentIQ is an AI-powered B2B account intelligence platform project. Its intended purpose is to analyze company data, estimate purchase likelihood, explain estimates, and help teams prioritize accounts. The repository currently contains a frontend-only login and registration UI, Account CRUD, CSV inspection and cleaning, and local SQLite storage for imported cleaned datasets. Account analysis and machine learning are planned, not implemented.

## Business problem and relevance

B2B teams may have many potential accounts but limited time to research and prioritize them. Account intelligence can help organize company signals and guide outreach. IntentIQ aims to support that workflow with transparent, data-grounded analysis. No customer dataset is bundled; current feature summaries are descriptive and do not provide purchase-intent predictions.

## Objectives

- Build a clear foundation for account data analysis and prioritization.
- Keep any future estimates explainable and grounded in actual input data.
- Separate the user interface, API, data storage, and model responsibilities.
- Protect sensitive company and account information.

## Current features and planned modules

**Implemented:** a React login and registration interface with client-side validation and mode switching, a FastAPI health endpoint, SQLite persistence, Account CRUD endpoints, CSV inspection and preview-only cleaning endpoints, persistent cleaned dataset import and management endpoints, and on-demand dataset feature summaries and descriptive analytics. The auth forms are presentation only; no credentials are sent, saved, or authenticated.

**Planned:** CSV-to-Account import, prioritization and explainability, model training and inference, dashboard visualizations, authentication, and production deployment. These features are not available yet.

## Technology stack

- **React** renders the browser interface; **Vite** runs and builds it.
- **Tailwind CSS** provides utility-based styling through its Vite plugin.
- **Python, FastAPI, and Uvicorn** provide the API application and local ASGI server; Python's standard `csv` module inspects uploaded CSV files.
- **SQLite with SQLAlchemy** stores Account records, dataset metadata, and persisted cleaned dataset records; a migration framework is not implemented.
- **Pandas, NumPy, scikit-learn, and Joblib** are approved future data-science tools; they are not installed or used yet.
- Recharts and Framer Motion are approved for future interface work when needed. Three.js is optional only where a meaningful 3D view is justified. None are currently installed.

## Architecture

The browser application is under `frontend/`. The API application is under `backend/app/`, initializes the SQLite schema at startup, provides Account CRUD routes, and reports database connectivity through its health route. ML functionality is not implemented. See [docs/architecture.md](docs/architecture.md).

## Repository structure

```text
frontend/
  src/
    assets/       Static assets (currently empty)
    components/   Reusable UI components (currently empty)
    pages/        Page-level UI (currently empty)
    services/     Frontend API integration (currently empty)
    App.jsx       Login and registration interface
    index.css     Tailwind import and base styles
    main.jsx      React entry point
  index.html
  package.json
  package-lock.json
  vite.config.js
backend/
  app/
    api/          Account and dataset routes plus Pydantic schemas
    database/     SQLite engine, session, base, Account and dataset models
    ml/           Future model modules (currently empty)
    services/     CSV inspection, cleaning, and dataset persistence
    main.py       FastAPI application, lifespan, and router registration
  requirements.txt      Runtime dependencies, including multipart upload parsing
  requirements-dev.txt  HTTP test client dependency
  tests/          Isolated database and CRUD API tests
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

## Database setup

The backend initializes the SQLite schema on application startup. From `backend/`, the default database file is `intentiq.db`. Set `INTENTIQ_DATABASE_URL` before startup to select another SQLite location; tests use isolated temporary database files. The `accounts` table stores company name, industry, website/domain, employee count, annual revenue, country/region, and database-generated creation/update timestamps. Company name is required and cannot be blank; optional fields allow nulls, employee count and revenue cannot be negative, and a non-null website must be unique. Dataset metadata and cleaned row JSON are stored in separate `datasets` and `dataset_records` tables. No migration framework exists yet; startup creates missing tables but does not migrate existing schemas.

## API reference

| Method | Path | Success | Behavior |
| --- | --- | --- | --- |
| `GET` | `/health` | `200` | Returns application status and `database.status` (`connected` or `unavailable`) without exposing connection details. |
| `POST` | `/accounts` | `201` | Creates an account and returns its fields, ID, and timestamps. Duplicate websites return `409`. |
| `GET` | `/accounts` | `200` | Returns all accounts as an array ordered by ID; returns `[]` when empty. |
| `GET` | `/accounts/{account_id}` | `200` | Returns one account. Missing accounts return `404`. |
| `PUT` | `/accounts/{account_id}` | `200` | Replaces an account. Missing accounts return `404`; duplicate websites return `409`. |
| `DELETE` | `/accounts/{account_id}` | `204` | Deletes an account and returns no response body. Missing accounts return `404`. |
| `POST` | `/datasets/upload` | `200` | Inspects one CSV upload and returns a validation and summary report. Does not store or import rows. |
| `POST` | `/datasets/clean` | `200` | Cleans a CSV in memory/temporary resources and returns a processing report and up to five cleaned records. Does not persist records. |
| `POST` | `/datasets` | `201` | Cleans and stores a CSV dataset atomically; returns metadata and at most five preview rows. |
| `GET` | `/datasets` | `200` | Lists dataset summaries, newest first; `limit` defaults to 25 (maximum 100), `offset` defaults to 0. |
| `GET` | `/datasets/{dataset_id}` | `200` | Returns metadata and cleaning summary, never all records. |
| `GET` | `/datasets/{dataset_id}/records` | `200` | Returns cleaned records in source order; `limit` defaults to 25 (maximum 100), `offset` defaults to 0. |
| `GET` | `/datasets/{dataset_id}/features` | `200` | Calculates dataset-specific features on demand and returns aggregate quality/statistics plus at most five feature rows. Missing datasets return `404`. |
| `GET` | `/datasets/{dataset_id}/analytics` | `200` | Returns descriptive dataset-level counts, quality, numeric summaries, and limited industry/country-region distributions. Missing datasets return `404`. |
| `DELETE` | `/datasets/{dataset_id}` | `204` | Deletes dataset metadata and records transactionally. |

Account create and update requests accept `company_name` (required), `industry`, `website`, `employee_count`, `annual_revenue`, and `country_region`. Optional fields may be null or omitted. PUT is a full replacement: omitted optional fields are reset to null. Blank company names, negative numeric values, malformed IDs, and non-positive IDs return `422`; a positive ID with no matching account returns `404`. Duplicate non-null websites return `409` with `{"detail":{"code":"account_conflict","message":"An account with this website/domain already exists."}}`. Missing records return a `detail` object with code `account_not_found`. Responses include the stored fields, integer ID, and creation/update timestamps. The list endpoint currently returns every account without pagination. Descriptive feature engineering and aggregate feature-quality statistics are available through `GET /datasets/{dataset_id}/features`; purchase-intent prediction and model-training APIs are not implemented yet.

### CSV upload validation

`POST /datasets/upload` accepts one multipart field named `file`. The filename must end in `.csv` and the content must be valid UTF-8 CSV; the request's MIME type is not used as proof of file type. The CSV file limit is 10 MiB, the complete multipart request limit is 10 MiB plus 64 KiB for boundaries and headers, the parser accepts at most 2,000 columns, and an individual parsed field may contain at most 131,072 Unicode characters (128 Ki characters). Empty files, missing or duplicate headers, malformed rows, invalid UTF-8, overlong fields, and files without data rows return a structured error. Unsupported filename extensions return `415`, oversized files or request bodies return `413`, and invalid CSV returns `400` (the column limit returns `422`).

The ASGI request-size guard runs before FastAPI parses multipart data. It checks `Content-Length` when present, then independently counts actual ASGI body bytes, so missing or misleading lengths do not bypass the limit. It rejects a declared length above the limit after the bounded body read, and rejects actual bytes as soon as they cross the limit. The guard spools request bytes to a temporary file after a 64 KiB in-memory threshold. A single ASGI body message may already have been allocated by the ASGI server before the guard can inspect it; configure the server or reverse proxy with compatible body limits for protection at the network edge as well. Starlette's multipart parser uses a spooled temporary file for uploaded files; the guard closes its request spool, the route closes the resulting `UploadFile`, and Starlette closes parser-created files on parsing errors.

### CSV cleaning and preprocessing

`POST /datasets/clean` accepts the same multipart `file` field, CSV format, 10 MiB file cap, request-body guard, 2,000-column limit, and 131,072-character field limit as `/datasets/upload`. It reuses the CSV validator and bounded upload reader. No dataset or cleaned rows are written to the accounts database.

Example PowerShell request:

```powershell
curl.exe -X POST "http://127.0.0.1:8000/datasets/clean" `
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

Dataset persistence stores uploaded business data, including unknown fields and invalid values retained by cleaning. Dataset APIs have no authentication or ownership controls and are for local development only. Do not expose this backend to untrusted users or deploy it publicly until access controls are implemented. Delete datasets when no longer needed; no automatic retention or deletion is configured.

### On-demand feature engineering

`GET /datasets/{dataset_id}/features` derives features from the selected dataset's normalized schema and persisted cleaned rows. It reads records in bounded batches, reports available canonical fields, and returns aggregate results with at most five feature examples. It does not save features or modify dataset metadata or records. A column absent from a dataset is reported as unavailable, not as missing for every row; unknown columns are retained in storage but are not automatically turned into features.

Available features are the valid integer `employee_count`, precision-preserving decimal-string `annual_revenue`, case/whitespace-normalized `industry` and combined `country_region`, `website_present` (presence only; URL/domain validity is not checked), and `profile_completeness`. Completeness is the ratio of populated valid values across canonical fields present in that dataset schema. Missing and invalid counts are reported separately; an empty required `company_name` is counted as both missing and invalid under the existing cleaner's required-field rule. Invalid numeric values do not become zero or count as complete. `NA` remains a value as in Task 08. No employee or revenue bands are created. Revenue currency is unknown, and `country_region` is not split into geographic facts.

These are descriptive data features, not purchase-intent scores or predictions. No model is trained, no category vocabulary is fitted, and no source row is changed. Future model preparation must keep missing and invalid values distinct and fit any learned encoders or scalers only on training data.

### Dataset analytics

`GET /datasets/{dataset_id}/analytics` returns descriptive summaries for one persisted dataset. It reports original rows, retained cleaned records, and exact duplicate rows removed; missing and invalid counts for available canonical fields; employee-count count/minimum/maximum; decimal-string revenue count/minimum/maximum; website presence and quality counts; profile completeness; and industry and combined country/region distributions when those fields exist. It does not calculate a unique-company count because company names are not reliable identifiers.

The optional `limit` query parameter controls each category distribution independently. It defaults to 10 and accepts 1–25. Categories sort by descending record count, then normalized value ascending; each distribution includes `distinct_values` and `omitted_distinct_values`. Unavailable field analytics are `null`; an available field with no populated values has zero counts and empty distributions or null numeric extrema/averages as applicable. The endpoint processes one dataset in ordered batches and does not modify stored rows or metadata. Revenue currency is unknown, country and region remain combined, and distributions are descriptive text groupings rather than taxonomy or geography normalization. No purchase-intent predictions or model training are provided.

Example request:

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/datasets/12/analytics?limit=5"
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

$account = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/accounts" `
  -ContentType "application/json" -Body $payload

Invoke-RestMethod -Uri "http://127.0.0.1:8000/accounts/$($account.id)"
```

## Data and privacy

No dataset is bundled. `/datasets/upload` and `/datasets/clean` remain transient; cleaning returns a report and at most five preview rows. `/datasets` deliberately persists cleaned records and metadata in the configured SQLite database until the dataset is deleted. The original CSV is not retained. Request spools and temporary duplicate-detection indexes may briefly contain uploaded data in operating-system temporary storage and are closed after processing. Dataset endpoints lack authentication and are local-development-only. Do not upload private customer data without authorization, expose the backend to untrusted users, or commit private account data, credentials, or tokens. Future data ingestion must document dataset provenance, permitted use, fields, retention, and privacy handling.

## Machine-learning methodology

No model or prediction functionality is implemented. When introduced, document the source and permitted use of training data, target definition, feature preparation, validation approach, model artifacts, explainability method, and known limitations. Do not present unvalidated or fabricated estimates as predictions.

## Testing

Run the backend database and API tests with:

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

The application currently has a frontend-only login and registration interface, SQLite Account persistence and CRUD endpoints, persistent cleaned dataset storage, on-demand dataset feature engineering, a database-aware health endpoint, CSV inspection, and transient CSV cleaning/preprocessing. It has no authentication service, CSV-to-account import, trained model, purchase-intent prediction, dashboard, or production deployment. Dataset APIs are not suitable for public deployment without access controls. Revenue currency and standardized geography are not available in the imported schema. Future work should add capabilities incrementally, with real data, appropriate validation, and clear explanations.

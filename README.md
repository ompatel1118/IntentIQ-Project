# IntentIQ

**Understand account intent. Prioritize the right B2B opportunities.**

IntentIQ is an AI-powered B2B account intelligence platform project. Its intended purpose is to analyze company data, estimate purchase likelihood, explain estimates, and help teams prioritize accounts. The repository currently contains a frontend-only login and registration UI, a SQLite Account schema, and a database-aware backend health endpoint. Account analysis and machine learning are planned, not implemented.

## Business problem and relevance

B2B teams may have many potential accounts but limited time to research and prioritize them. Account intelligence can help organize company signals and guide outreach. IntentIQ aims to support that workflow with transparent, data-grounded analysis. No customer data, predictions, or business analytics are included in the current foundation.

## Objectives

- Build a clear foundation for account data analysis and prioritization.
- Keep any future estimates explainable and grounded in actual input data.
- Separate the user interface, API, data storage, and model responsibilities.
- Protect sensitive company and account information.

## Current features and planned modules

**Implemented:** a React login and registration interface with client-side validation and mode switching, a FastAPI health endpoint, SQLite persistence, Account CRUD endpoints, and a CSV inspection endpoint. The auth forms are presentation only; no credentials are sent, saved, or authenticated. CSV uploads are validated and summarized but are not imported or retained.

**Planned:** account data ingestion, prioritization and explainability, model training and inference, dashboard visualizations, authentication, and production deployment. These features are not available yet.

## Technology stack

- **React** renders the browser interface; **Vite** runs and builds it.
- **Tailwind CSS** provides utility-based styling through its Vite plugin.
- **Python, FastAPI, and Uvicorn** provide the API application and local ASGI server; Python's standard `csv` module inspects uploaded CSV files.
- **SQLite with SQLAlchemy** stores account records; a migration framework is not implemented.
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
    database/     SQLite engine, session, base, and Account model
    ml/           Future model modules (currently empty)
    services/     CSV inspection and future business services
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

The backend initializes the SQLite schema on application startup. From `backend/`, the default database file is `intentiq.db`. Set `INTENTIQ_DATABASE_URL` before startup to select another SQLite location; tests use isolated temporary database files. The `accounts` table stores company name, industry, website/domain, employee count, annual revenue, country/region, and database-generated creation/update timestamps. Company name is required and cannot be blank; optional fields allow nulls, employee count and revenue cannot be negative, and a non-null website must be unique. No migration framework exists yet.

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

Account create and update requests accept `company_name` (required), `industry`, `website`, `employee_count`, `annual_revenue`, and `country_region`. Optional fields may be null or omitted. PUT is a full replacement: omitted optional fields are reset to null. Blank company names, negative numeric values, malformed IDs, and non-positive IDs return `422`; a positive ID with no matching account returns `404`. Duplicate non-null websites return `409` with `{"detail":{"code":"account_conflict","message":"An account with this website/domain already exists."}}`. Missing records return a `detail` object with code `account_not_found`. Responses include the stored fields, integer ID, and creation/update timestamps. The list endpoint currently returns every account without pagination. No prediction or analytics API exists yet.

### CSV upload validation

`POST /datasets/upload` accepts one multipart field named `file`. The filename must end in `.csv` and the content must be valid UTF-8 CSV; the request's MIME type is not used as proof of file type. The CSV file limit is 10 MiB, the complete multipart request limit is 10 MiB plus 64 KiB for boundaries and headers, the parser accepts at most 2,000 columns, and an individual parsed field may contain at most 131,072 Unicode characters (128 Ki characters). Empty files, missing or duplicate headers, malformed rows, invalid UTF-8, overlong fields, and files without data rows return a structured error. Unsupported filename extensions return `415`, oversized files or request bodies return `413`, and invalid CSV returns `400` (the column limit returns `422`).

The ASGI request-size guard runs before FastAPI parses multipart data. It checks `Content-Length` when present, then independently counts actual ASGI body bytes, so missing or misleading lengths do not bypass the limit. It rejects a declared length above the limit after the bounded body read, and rejects actual bytes as soon as they cross the limit. The guard spools request bytes to a temporary file after a 64 KiB in-memory threshold. A single ASGI body message may already have been allocated by the ASGI server before the guard can inspect it; configure the server or reverse proxy with compatible body limits for protection at the network edge as well. Starlette's multipart parser uses a spooled temporary file for uploaded files; the guard closes its request spool, the route closes the resulting `UploadFile`, and Starlette closes parser-created files on parsing errors.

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

No dataset is bundled. CSV uploads are parsed for a transient validation report only; uploaded files and rows are not retained beyond the request or imported, though temporary request and duplicate-index files may briefly contain upload data on the operating system's temporary storage. Do not upload private customer data without authorization, and do not commit private account data, credentials, or tokens. Future data ingestion must document dataset provenance, permitted use, fields, retention, and privacy handling.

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

The application currently has a frontend-only login and registration interface, SQLite Account persistence and CRUD endpoints, a database-aware health endpoint, and transient CSV inspection. It has no authentication service, CSV-to-account import, trained model, dashboard, or production deployment. Future work should add these capabilities incrementally, with real data, appropriate validation, and clear explanations.

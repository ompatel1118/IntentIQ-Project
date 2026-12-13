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

**Implemented:** a React login and registration interface with client-side validation and mode switching, a FastAPI health endpoint, SQLite persistence, and Account CRUD endpoints. The auth forms are presentation only; no credentials are sent, saved, or authenticated.

**Planned:** account data ingestion, prioritization and explainability, model training and inference, dashboard visualizations, authentication, and production deployment. These features are not available yet.

## Technology stack

- **React** renders the browser interface; **Vite** runs and builds it.
- **Tailwind CSS** provides utility-based styling through its Vite plugin.
- **Python, FastAPI, and Uvicorn** provide the API application and local ASGI server.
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
    api/          Account routes and Pydantic request/response schemas
    database/     SQLite engine, session, base, and Account model
    ml/           Future model modules (currently empty)
    services/     Future business services (currently empty)
    main.py       FastAPI application, lifespan, and router registration
  requirements.txt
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

Account create and update requests accept `company_name` (required), `industry`, `website`, `employee_count`, `annual_revenue`, and `country_region`. Optional fields may be null or omitted. PUT is a full replacement: omitted optional fields are reset to null. Blank company names, negative numeric values, malformed IDs, and non-positive IDs return `422`; a positive ID with no matching account returns `404`. Duplicate non-null websites return `409` with `{"detail":{"code":"account_conflict","message":"An account with this website/domain already exists."}}`. Missing records return a `detail` object with code `account_not_found`. Responses include the stored fields, integer ID, and creation/update timestamps. The list endpoint currently returns every account without pagination. No prediction or analytics API exists yet.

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

No dataset is bundled or consumed by the current application. Do not commit private customer or account data, credentials, or tokens. Future dataset provenance, permitted use, fields, retention, and privacy handling must be documented before data ingestion is implemented.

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

The application currently has a frontend-only login and registration interface, SQLite Account persistence, CRUD endpoints, and a database-aware health endpoint. It has no authentication service, account data ingestion, trained model, dashboard, or production deployment. Future work should add these capabilities incrementally, with real data, appropriate validation, and clear explanations.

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

**Implemented:** a React login and registration interface with client-side validation and mode switching, a FastAPI `GET /health` endpoint, and a SQLite database foundation with an Account table. The auth forms are presentation only; no credentials are sent, saved, or authenticated. There are no account CRUD API routes yet.

**Planned:** account ingestion and management APIs, prioritization and explainability, model training and inference, dashboard visualizations, authentication, and production deployment. These features are not available yet.

## Technology stack

- **React** renders the browser interface; **Vite** runs and builds it.
- **Tailwind CSS** provides utility-based styling through its Vite plugin.
- **Python, FastAPI, and Uvicorn** provide the API application and local ASGI server.
- **SQLite with SQLAlchemy** stores the current account schema; application data APIs and migrations are not implemented.
- **Pandas, NumPy, scikit-learn, and Joblib** are approved future data-science tools; they are not installed or used yet.
- Recharts and Framer Motion are approved for future interface work when needed. Three.js is optional only where a meaningful 3D view is justified. None are currently installed.

## Architecture

The browser application is under `frontend/`. The API application is under `backend/app/`, initializes the SQLite schema at startup, and reports database connectivity through its health route. Account APIs and ML functionality are not implemented. See [docs/architecture.md](docs/architecture.md).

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
    api/          Future API modules (currently empty)
    database/     SQLite engine, session, base, and Account model
    ml/           Future model modules (currently empty)
    services/     Future business services (currently empty)
    main.py       FastAPI application and health endpoint
  requirements.txt
  tests/          Isolated database foundation tests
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

The backend initializes the SQLite schema on application startup. From `backend/`, the default database file is `intentiq.db`. Set `INTENTIQ_DATABASE_URL` before startup to select another SQLite location; tests use isolated temporary database files. The `accounts` table stores company name, industry, website/domain, employee count, annual revenue, country/region, and database-generated creation/update timestamps. Company name is required and cannot be blank; optional fields allow nulls, employee count and revenue cannot be negative, and a non-null website must be unique. No migration framework or account CRUD API exists yet.

## API reference

| Method | Path | Current behavior |
| --- | --- | --- |
| `GET` | `/health` | Returns application status and `database.status` (`connected` or `unavailable`) without exposing connection details |

No account, prediction, or analytics API exists yet.

## Data and privacy

No dataset is bundled or consumed by the current application. Do not commit private customer or account data, credentials, or tokens. Future dataset provenance, permitted use, fields, retention, and privacy handling must be documented before data ingestion is implemented.

## Machine-learning methodology

No model or prediction functionality is implemented. When introduced, document the source and permitted use of training data, target definition, feature preparation, validation approach, model artifacts, explainability method, and known limitations. Do not present unvalidated or fabricated estimates as predictions.

## Testing

Run the database foundation tests with:

```powershell
Set-Location backend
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

The application currently has a frontend-only login and registration interface, a SQLite account schema, and a database-aware health endpoint. It has no authentication service, account ingestion or CRUD API, trained model, dashboard, or production deployment. Future work should add these capabilities incrementally, with real data, appropriate validation, and clear explanations.

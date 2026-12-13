# IntentIQ

**Understand account intent. Prioritize the right B2B opportunities.**

IntentIQ is an AI-powered B2B account intelligence platform project. Its intended purpose is to analyze company data, estimate purchase likelihood, explain estimates, and help teams prioritize accounts. The repository currently contains only a starter frontend and a minimal backend health endpoint; account analysis and machine learning are planned, not implemented.

## Business problem and relevance

B2B teams may have many potential accounts but limited time to research and prioritize them. Account intelligence can help organize company signals and guide outreach. IntentIQ aims to support that workflow with transparent, data-grounded analysis. No customer data, predictions, or business analytics are included in the current foundation.

## Objectives

- Build a clear foundation for account data analysis and prioritization.
- Keep any future estimates explainable and grounded in actual input data.
- Separate the user interface, API, data storage, and model responsibilities.
- Protect sensitive company and account information.

## Current features and planned modules

**Implemented:** a minimal React page displaying IntentIQ, a FastAPI `GET /health` endpoint, and local development configuration.

**Planned:** account ingestion and management, prioritization and explainability, database persistence, model training and inference, dashboard visualizations, authentication, and production deployment. These features are not available yet.

## Technology stack

- **React** renders the browser interface; **Vite** runs and builds it.
- **Tailwind CSS** provides utility-based styling through its Vite plugin.
- **Python, FastAPI, and Uvicorn** provide the API application and local ASGI server.
- **SQLite** is the approved future database; it is not configured yet.
- **Pandas, NumPy, scikit-learn, and Joblib** are approved future data-science tools; they are not installed or used yet.
- Recharts and Framer Motion are approved for future interface work when needed. Three.js is optional only where a meaningful 3D view is justified. None are currently installed.

## Architecture

The browser application is under `frontend/`. The API application is under `backend/app/` and currently owns only the health route and local CORS configuration. Future data, database, and ML responsibilities have designated folders but are not implemented. See [docs/architecture.md](docs/architecture.md).

## Repository structure

```text
frontend/
  src/
    assets/       Static assets (currently empty)
    components/   Reusable UI components (currently empty)
    pages/        Page-level UI (currently empty)
    services/     Frontend API integration (currently empty)
    App.jsx       Initial IntentIQ screen
    index.css     Tailwind import and base styles
    main.jsx      React entry point
  index.html
  package.json
  package-lock.json
  vite.config.js
backend/
  app/
    api/          Future API modules (currently empty)
    database/     Future persistence modules (currently empty)
    ml/           Future model modules (currently empty)
    services/     Future business services (currently empty)
    main.py       FastAPI application and health endpoint
  requirements.txt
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

No database connection, schema, or migration exists yet. SQLite is planned; there are currently no database setup commands.

## API reference

| Method | Path | Current behavior |
| --- | --- | --- |
| `GET` | `/health` | Returns `{"status":"ok","service":"IntentIQ API"}` |

No account, prediction, or analytics API exists yet.

## Data and privacy

No dataset is bundled or consumed by the current application. Do not commit private customer or account data, credentials, or tokens. Future dataset provenance, permitted use, fields, retention, and privacy handling must be documented before data ingestion is implemented.

## Machine-learning methodology

No model or prediction functionality is implemented. When introduced, document the source and permitted use of training data, target definition, feature preparation, validation approach, model artifacts, explainability method, and known limitations. Do not present unvalidated or fabricated estimates as predictions.

## Testing

The current foundation has no automated test suite. Verify the frontend build with:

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

The application currently has a placeholder screen and one health endpoint. It has no authentication, account data ingestion, database, trained model, dashboard, or production deployment. Future work should add these capabilities incrementally, with real data, appropriate validation, and clear explanations.

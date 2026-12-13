# IntentIQ Architecture

This document describes the repository as it is currently implemented. Planned elements are identified explicitly and are not working components yet.

## Current system

```text
Browser
  └── React application (Vite development server, port 5173)
        └── Login and registration UI (client-side only)

Local development client
  └── FastAPI application (Uvicorn, port 8000)
        ├── Startup initializes SQLAlchemy metadata in SQLite
        ├── /accounts → Account CRUD routes and Pydantic schemas
        ├── POST /datasets/upload → bounded CSV inspection report
        ├── POST /datasets/clean → validated CSV cleaning report/preview
        └── GET /health → app status and database connectivity status

SQLite database (default: backend/intentiq.db)
  └── accounts table
```

The frontend and backend run as separate local applications. The API enables CORS for `http://127.0.0.1:5173` and `http://localhost:5173`. The login and registration forms validate input in the browser only; they make no API calls and do not save credentials. The FastAPI lifespan creates missing database tables on startup. `GET /health` reports app status separately from database connectivity and does not return driver error details. The dataset router validates, summarizes, and cleans CSV content without importing it into the Account database or retaining it beyond the request. A pure ASGI request-size guard runs before multipart parsing on both dataset endpoints, enforcing a 10 MiB file allowance plus 64 KiB multipart overhead by counting actual request bytes as well as checking any declared `Content-Length`; a declared over-limit body is rejected after the bounded read, while actual over-limit bytes are rejected immediately. It spools the request body with a 64 KiB in-memory threshold and closes that temporary resource on success, rejection, disconnect, and application errors. The request spool and SQLite duplicate indexes can briefly write uploaded data to operating-system temporary storage; both are closed at request completion. A single oversized ASGI receive message may already have been allocated by the server before inspection; deploy with a compatible server or reverse-proxy body limit for network-edge protection. Starlette's parser spools file parts to temporary storage and closes them on parse failure; endpoints close their `UploadFile` in all handler outcomes. There is currently no authentication, shared configuration, or production CORS configuration.

## Implemented components

### Frontend

- `frontend/src/main.jsx` mounts the React application.
- `frontend/src/App.jsx` renders the login and registration experience, including mode switching, visibility toggles, and client-side validation.
- `frontend/src/index.css` imports Tailwind CSS and applies base styles.
- `frontend/vite.config.js` configures React, Tailwind's Vite plugin, and the local development server.

### Backend

- `backend/app/main.py` creates the FastAPI application, applies the dataset request-size guard before multipart parsing, configures local CORS, initializes the database at startup, and registers the account and dataset routers plus `GET /health`.
- `backend/app/api/accounts.py` implements account creation, listing, retrieval, full replacement, and deletion. It maps missing records to 404 and website uniqueness conflicts to 409.
- `backend/app/api/datasets.py` accepts bounded multipart file uploads, enforces the 10 MiB file read limit, closes the upload in a `finally` block, and maps CSV validation errors to HTTP responses.
- `POST /datasets/upload` returns a CSV validation and summary report. `POST /datasets/clean` returns normalized column mappings, cleaned row counts, missing/invalid counts, duplicate removal counts, and a five-record preview.
- `backend/app/api/schemas.py` validates request data and serializes account responses with Pydantic.
- `backend/app/services/csv_inspection.py` validates UTF-8 CSV structure, limits headers to 2,000 columns and fields to 131,072 Unicode characters, and reports row/column counts, inferred types, a five-row preview, blank-cell counts, and duplicate-row counts. It uses the Python standard library and a disposable SQLite duplicate index; a lock serializes CSV parsing while the process-global field-size limit is changed and restored. The temporary index may hold transient row content on disk, is closed after inspection, and does not import rows into application storage.
- `backend/app/services/data_cleaning.py` streams the same validated row iterator, normalizes headers, trims text, maps documented null markers to missing values, validates common account fields (including the SQLite signed 64-bit employee-count maximum), reports invalid examples, and removes duplicate cleaned records using a disposable SQLite index. It preserves unknown columns and returns only a bounded preview/report; it does not persist cleaned records.
- `backend/app/database/session.py` centralizes the SQLite URL, SQLAlchemy engine and request-scoped session dependency, initialization, and connectivity check.
- `backend/app/database/base.py` declares the SQLAlchemy declarative base.
- `backend/app/database/models.py` defines the `Account` table and database constraints.
- `backend/tests/test_accounts_api.py` verifies the CRUD routes, validation, conflicts, empty results, and health response using a temporary database.
- `backend/tests/test_datasets_api.py` verifies CSV upload validation and reports using temporary files and an isolated database.
- `backend/tests/test_database.py` verifies database initialization, connectivity, persistence, and integrity constraints using temporary database files.
- `backend/requirements.txt` declares FastAPI, Uvicorn, and SQLAlchemy.
- `backend/requirements-dev.txt` adds HTTPX2 for FastAPI's test client.
- `python-multipart` in `backend/requirements.txt` enables FastAPI multipart file parsing.

## Planned boundaries

The following folders are currently empty and reserved for task-driven additions:

- `frontend/src/components/`, `pages/`, `services/`, and `assets/`.
- `backend/app/ml/`.
- `docs/` for project documentation.

Planned system capabilities include real authentication, account data ingestion, validated model inference and explanations, and user-facing account prioritization. SQLite persistence currently has no migration framework; there is no auth service, dataset, or model. Add components only when their implementation is in scope.

## Local development

- Frontend: `http://127.0.0.1:5173`
- Backend health: `http://127.0.0.1:8000/health`
- Backend OpenAPI UI: `http://127.0.0.1:8000/docs`

See the root README for setup commands.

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
        ├── /datasets → persistent cleaned dataset import and management
        ├── GET /datasets/{id}/features → on-demand feature summary and preview
        ├── GET /datasets/{id}/analytics → per-dataset descriptive analytics
        └── GET /health → app status and database connectivity status

SQLite database (default: backend/intentiq.db)
  ├── accounts table
  ├── datasets table (metadata and compact cleaning summary)
  └── dataset_records table (cleaned row JSON and source row number)
```

The frontend and backend run as separate local applications. The API enables CORS for `http://127.0.0.1:5173` and `http://localhost:5173`. Login and registration validate input in the browser only; they make no API calls and do not save credentials. FastAPI startup creates missing database tables; there is no migration framework. `/datasets/upload` and `/datasets/clean` remain transient inspection and preview paths. `POST /datasets` separately cleans and persists unique cleaned rows plus metadata, in bounded insert batches and one transaction; parser or database failures roll back the complete import. Dataset listing and record retrieval are paginated, detail returns summary only, and deletion explicitly removes child records and metadata in one transaction. Imports are limited to 50,000 original data rows and 20 stored datasets, in addition to the existing CSV request, file, column, and field limits. `GET /datasets/{id}/features` reads the dataset's normalized schema and cleaned JSON rows in ordered batches and returns deterministic, schema-aware features and aggregate quality counts with at most five preview records. Feature generation is on demand and does not write to dataset storage. Dataset records are separate from Account rows. The ASGI request-size guard runs before multipart parsing for all three POST dataset paths, enforcing the 10 MiB file allowance plus 64 KiB multipart overhead by counting actual request bytes as well as checking any declared `Content-Length`. A single oversized ASGI receive message may already have been allocated by the server before inspection; a compatible server or reverse-proxy body limit is also needed for network-edge protection. Starlette spools upload parts to temporary storage; route handlers close `UploadFile` in all outcomes. The request spool and temporary SQLite duplicate indexes may briefly contain uploaded data. Persistent dataset records include unknown fields and invalid supported-field values retained by cleaning; the original CSV is not stored. Dataset APIs have no authentication or ownership controls and are for local development only. Do not expose them to untrusted users or publicly deploy them without access controls. Production CORS configuration is not implemented.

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
- `POST /datasets` persists cleaned dataset metadata and unique cleaned rows; list, detail, paginated record, and delete routes manage stored datasets.
- `GET /datasets/{dataset_id}/features` returns an on-demand feature summary and a maximum five-row feature preview without modifying source records.
- `GET /datasets/{dataset_id}/analytics` returns per-dataset record counts, available-field quality metrics, numeric summaries, profile completeness, and capped industry and country/region distributions. It reuses the feature-engineering scan in ascending source-row batches of 500 and does not write to dataset storage.
- `backend/app/api/schemas.py` validates request data and serializes account responses with Pydantic.
- `backend/app/services/csv_inspection.py` validates UTF-8 CSV structure, limits headers to 2,000 columns and fields to 131,072 Unicode characters, and reports row/column counts, inferred types, a five-row preview, blank-cell counts, and duplicate-row counts. It uses the Python standard library and a disposable SQLite duplicate index; a lock serializes CSV parsing while the process-global field-size limit is changed and restored. The temporary index may hold transient row content on disk, is closed after inspection, and does not import rows into application storage.
- `backend/app/services/data_cleaning.py` streams the same validated row iterator, normalizes headers, trims text, maps documented null markers to missing values, validates common account fields (including the SQLite signed 64-bit employee-count maximum), reports invalid examples, and removes duplicate cleaned records using a disposable SQLite index. It preserves unknown columns and returns a bounded preview/report; an optional row consumer supports persistence without retaining the complete dataset in Python memory.
- `backend/app/services/dataset_storage.py` stores dataset metadata and unique cleaned rows using bounded insert batches in one transaction, enforces import/storage limits, sanitizes display filenames, and explicitly removes child records during deletion.
- `backend/app/services/feature_engineering.py` uses each dataset's normalized schema and processes stored records in bounded batches. It derives employee count, annual revenue, normalized industry and combined geography, website presence, and profile completeness; missing, invalid, and unavailable values remain distinct. The dataset analytics route reuses this single scan for record/quality summaries and limited normalized category distributions. It computes results on demand and does not write derived features or analytics.
- `backend/app/database/session.py` centralizes the SQLite URL, SQLAlchemy engine and request-scoped session dependency, initialization, and connectivity check.
- `backend/app/database/base.py` declares the SQLAlchemy declarative base.
- `backend/app/database/models.py` defines separate `Account`, `Dataset`, and `DatasetRecord` tables. Variable dataset columns use JSON text; no per-upload tables or original CSV files are created.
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

Planned system capabilities include real authentication, CSV-to-Account import, model training, validated inference and explanations, and user-facing account prioritization. Feature engineering currently provides descriptive dataset features only; it does not produce predictions. Revenue currency and separate country/region fields are not available. SQLite persistence currently has no migration framework. Dataset APIs have no authentication and are limited to local development until access controls are implemented. Add components only when their implementation is in scope.

## Local development

- Frontend: `http://127.0.0.1:5173`
- Backend health: `http://127.0.0.1:8000/health`
- Backend OpenAPI UI: `http://127.0.0.1:8000/docs`

See the root README for setup commands.

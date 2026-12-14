# IntentIQ Architecture

This document describes the repository as it is currently implemented. Planned elements are identified explicitly and are not working components yet.

## Current system

```text
Browser
  └── React application (Vite development server, port 5173)
        ├── Login and registration UI (FastAPI authentication API)
        └── Dashboard workspace (in-memory bearer token; user-scoped API calls)

FastAPI backend
  └── FastAPI application (Uvicorn, port 8000)
        ├── Startup initializes tables, applies ownership migration, and optionally claims legacy rows
        ├── /auth → registration, login, current-user, and logout routes
        ├── /accounts → Account CRUD routes and Pydantic schemas
        ├── POST /datasets/upload → bounded CSV inspection report
        ├── POST /datasets/clean → validated CSV cleaning report/preview
        ├── /datasets → persistent cleaned dataset import and management
        ├── GET /datasets/{id}/features → on-demand feature summary and preview
        ├── GET /datasets/{id}/analytics → per-dataset descriptive analytics
        ├── /ml → scikit-learn model training, evaluation, prediction, ranking & SHAP explanations
        ├── POST /demo/seed → user-scoped demo accounts and B2B intent datasets
        └── GET /health → app status and database connectivity status

SQLite database (default: backend/intentiq.db)
  ├── users table (normalized email and Argon2id password hash)
  ├── auth_sessions table (hashed opaque tokens, expiration, revocation)
  ├── auth_rate_limit_buckets table (HMACed identity buckets and fixed-window counters)
  ├── accounts table
  ├── datasets table (metadata, owner, and compact cleaning summary)
  ├── dataset_records table (cleaned row JSON and source row number)
  └── ml_models table (trained model metadata, metrics, limitations, and joblib artifact reference)
```

The frontend and backend run as separate applications. CORS permits only `http://127.0.0.1:5173` and `http://localhost:5173` by default. `INTENTIQ_ALLOWED_ORIGINS` configures exact origins; wildcard origins are rejected and non-local origins require HTTPS. `backend/app/config.py` loads `backend/.env` using python-dotenv without overriding values already supplied by the process environment. Startup requires `INTENTIQ_RATE_LIMIT_HMAC_KEY` to contain at least 32 bytes. Registration hashes passwords with Argon2id. Login issues a cryptographically random opaque bearer token; only its SHA-256 hash is stored in `auth_sessions`. Sessions expire after 12 hours and logout revokes them. The frontend keeps the token in memory, not local or session storage. `/health` remains public; every Account and dataset route requires a valid session. Account list/read/update/delete operations filter by owner, and dataset operations verify ownership before accessing records, features, analytics, or deletion.

Login limits are 5 attempts per normalized email and 30 attempts per client IP per 15 minutes. Registration limits are 5 attempts per IP per hour and 3 per normalized email per day. A successful login clears that email's login bucket. Exceeding a limit returns `429` with a numeric `Retry-After` header. Rate-limit identifiers are HMAC-SHA256 hashed with the configured key; raw email and IP values are not stored in `auth_rate_limit_buckets`. Updates use SQLite `BEGIN IMMEDIATE` transactions so independent sessions sharing one SQLite database serialize bucket changes. `INTENTIQ_TRUSTED_PROXY_CIDRS` defaults to empty; `X-Forwarded-For` is used only when the direct peer matches a configured trusted network, and the trusted proxy chain is walked from the nearest hop. Keep the HMAC key stable or active counters reset when it changes. This limiter is for the current single-host SQLite deployment; multi-host deployments require shared storage or an edge limiter.

Startup creates missing tables and runs a SQLite ownership migration. Existing Account and Dataset rows receive nullable owner IDs without data deletion. They remain inaccessible through user-scoped APIs unless an operator explicitly sets `INTENTIQ_BOOTSTRAP_EMAIL` and `INTENTIQ_BOOTSTRAP_PASSWORD` to create or select an owner and assign all unowned rows. The bootstrap password must be kept secret and removed from the environment after migration. The migration handles the project's known schema, including changing account website uniqueness from global to per-owner; it stops on an unsupported custom Account schema rather than attempting a lossy migration. Back up existing databases before upgrading. This migration is application code, not a general migration framework.

`/datasets/upload` and `/datasets/clean` remain transient inspection and preview paths. `POST /datasets` separately cleans and persists unique cleaned rows plus metadata, in bounded insert batches and one transaction; parser or database failures roll back the complete import. Dataset listing and record retrieval are paginated, detail returns summary only, and deletion explicitly removes child records and metadata in one transaction. Imports are limited to 50,000 original data rows and 20 stored datasets per owner, in addition to the existing CSV request, file, column, and field limits. Feature and analytics processing reads ordered batches and does not mutate dataset storage. The ASGI request-size guard runs before multipart parsing for all three POST dataset paths, enforcing the 10 MiB file allowance plus 64 KiB multipart overhead by counting actual request bytes as well as checking any declared `Content-Length`. A single oversized ASGI receive message may already have been allocated by the server before inspection; a compatible server or reverse-proxy body limit is also needed for network-edge protection. Starlette spools upload parts to temporary storage; route handlers close `UploadFile` in all outcomes. The request spool and temporary SQLite duplicate indexes may briefly contain uploaded data. Persistent dataset records include unknown fields and invalid supported-field values retained by cleaning; the original CSV is not stored.

## Implemented components

### Frontend

- `frontend/src/main.jsx` mounts the React application.
- `frontend/src/App.jsx` connects the preserved login and registration experience to the auth API, handles session expiry and logout, and renders the dashboard only while the app has an in-memory session.
- `frontend/src/pages/Dashboard.jsx` implements Overview, Datasets, Analytics, and Accounts views. It reads real dataset/account API responses, supports CSV inspect → clean preview → import, dataset selection/details/record pagination/deletion, and Account list/create/edit/delete. Charts are CSS category bars based on analytics API values; no sample metrics or synthetic progress are used.
- `frontend/src/pages/dashboard.css` provides responsive Midnight AI dashboard styling and reduced-motion behavior.
- `frontend/src/services/api.js` contains the browser API client and in-memory bearer token handling. `VITE_API_BASE_URL` overrides its default local API origin (`http://127.0.0.1:8000`).
- `frontend/src/index.css` imports Tailwind CSS and applies base and login styles.
- `frontend/vite.config.js` configures React, Tailwind's Vite plugin, and the local development server.

### Backend

- `backend/app/main.py` creates the FastAPI app, applies the request-size guard before multipart parsing, validates CORS origins and required rate-limit configuration, initializes/migrates SQLite, optionally assigns legacy rows to an explicitly configured owner, and registers auth, account, and dataset routers plus public `GET /health`.
- `backend/app/api/auth.py` implements registration, login, current-user retrieval, and logout. Registration and login use the shared SQLite limiter; credentials failures are generic; sessions are revoked on logout.
- `backend/app/services/auth_rate_limiter.py` HMACs normalized email/IP identifiers, resolves client IPs using direct socket information unless a trusted proxy CIDR is configured, atomically reserves rate buckets, resets successful-login email buckets, and computes retry times.
- `backend/app/config.py` loads the backend-local ignored `.env` file and validates the HMAC key and optional trusted-proxy CIDRs.
- `backend/app/services/authentication.py` implements Argon2id password hashing, opaque random bearer tokens stored by hash, 12-hour expiry checks, current-user resolution, and explicit legacy-row bootstrap.
- `backend/app/api/accounts.py` implements user-scoped account creation, listing, retrieval, full replacement, and deletion. It maps missing or foreign-owned records to 404 and same-owner website uniqueness conflicts to 409.
- `backend/app/api/datasets.py` requires a session for every route, scopes dataset operations to the current owner, accepts bounded multipart uploads, enforces the 10 MiB file read limit, and closes uploads in a `finally` block.
- `POST /datasets/upload` returns a CSV validation and summary report. `POST /datasets/clean` returns normalized column mappings, cleaned row counts, missing/invalid counts, duplicate removal counts, and a five-record preview.
- `POST /datasets` persists cleaned dataset metadata and unique cleaned rows; list, detail, paginated record, and delete routes manage stored datasets.
- `GET /datasets/{dataset_id}/features` returns an on-demand feature summary and a maximum five-row feature preview without modifying source records.
- `GET /datasets/{dataset_id}/analytics` returns per-dataset record counts, available-field quality metrics, numeric summaries, profile completeness, and capped industry and country/region distributions. It reuses the feature-engineering scan in ascending source-row batches of 500 and does not write to dataset storage.
- `backend/app/api/schemas.py` validates request data and serializes account responses with Pydantic.
- `backend/app/services/csv_inspection.py` validates UTF-8 CSV structure, limits headers to 2,000 columns and fields to 131,072 Unicode characters, and reports row/column counts, inferred types, a five-row preview, blank-cell counts, and duplicate-row counts. It uses the Python standard library and a disposable SQLite duplicate index; a lock serializes CSV parsing while the process-global field-size limit is changed and restored. The temporary index may hold transient row content on disk, is closed after inspection, and does not import rows into application storage.
- `backend/app/services/data_cleaning.py` streams the same validated row iterator, normalizes headers, trims text, maps documented null markers to missing values, validates common account fields (including the SQLite signed 64-bit employee-count maximum), reports invalid examples, and removes duplicate cleaned records using a disposable SQLite index. It preserves unknown columns and returns a bounded preview/report; an optional row consumer supports persistence without retaining the complete dataset in Python memory.
- `backend/app/services/dataset_storage.py` stores dataset metadata and unique cleaned rows using bounded insert batches in one transaction, enforces import/storage limits, sanitizes display filenames, and explicitly removes child records during deletion.
- `backend/app/services/feature_engineering.py` uses each dataset's normalized schema and processes stored records in bounded batches. It derives employee count, annual revenue, normalized industry and combined geography, website presence, and profile completeness; missing, invalid, and unavailable values remain distinct. The dataset analytics route reuses this single scan for record/quality summaries and limited normalized category distributions. It computes results on demand and does not write derived features or analytics.
- `backend/app/database/session.py` centralizes the SQLite URL, SQLAlchemy engine and request-scoped session dependency, foreign-key enforcement, the non-destructive known-schema ownership migration, and connectivity check.
- `backend/app/database/base.py` declares the SQLAlchemy declarative base.
- `backend/app/database/models.py` defines `User`, `AuthSession`, `AuthRateLimitBucket`, `Account`, `Dataset`, and `DatasetRecord`. Account and Dataset rows carry nullable owner IDs; variable dataset columns use JSON text, with no per-upload tables or original CSV files.
- `backend/tests/test_accounts_api.py` verifies the CRUD routes, validation, conflicts, empty results, and health response using a temporary database.
- `backend/tests/test_auth_api.py` verifies registration/login, request limits, logout/expiry, unauthorized requests, ownership isolation, and existing API workflows.
- `backend/tests/test_auth_rate_limiter.py` verifies HMAC-only identifiers, fixed-window expiry, independent email/IP buckets, concurrent sessions, dotenv loading, fail-closed configuration, and trusted-proxy parsing.
- `backend/tests/test_datasets_api.py` verifies CSV upload validation and reports using temporary files and an isolated database.
- `backend/tests/test_database.py` verifies database initialization, connectivity, persistence, and integrity constraints using temporary database files.
- `backend/requirements.txt` declares FastAPI, Uvicorn, SQLAlchemy, `pwdlib[argon2]` for password hashing, and `python-dotenv` for loading the ignored backend configuration file.
- `backend/requirements-dev.txt` adds the HTTP client dependency for FastAPI's test client.
- `python-multipart` in `backend/requirements.txt` enables FastAPI multipart file parsing.

## Planned boundaries

The following folders are currently empty and reserved for task-driven additions:

- `frontend/src/components/` and `assets/`.
- `backend/app/ml/`.

Planned system capabilities include CSV-to-Account import, password recovery, MFA, refresh tokens, and persistent browser sessions; reloading the page requires signing in again. Use HTTPS for non-local deployments and set an explicit CORS allowlist. ML models are trained on user-supplied or demo labeled datasets using scikit-learn pipelines and explained via SHAP TreeExplainer/LinearExplainer; predictions reflect patterns in the training data and include explicit sample-size and evaluation limitations. SQLite migration logic supports the existing project schema but is not a general migration framework.

## Local development

- Frontend: `http://127.0.0.1:5173`
- Backend health: `http://127.0.0.1:8000/health`
- Backend OpenAPI UI: `http://127.0.0.1:8000/docs`

See the root README for setup commands.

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
        └── GET /health → app status and database connectivity status

SQLite database (default: backend/intentiq.db)
  └── accounts table
```

The frontend and backend run as separate local applications. The API enables CORS for `http://127.0.0.1:5173` and `http://localhost:5173`. The login and registration forms validate input in the browser only; they make no API calls and do not save credentials. The FastAPI lifespan creates missing database tables on startup. `GET /health` reports app status separately from database connectivity and does not return driver error details. There is currently no authentication, shared configuration, or production CORS configuration.

## Implemented components

### Frontend

- `frontend/src/main.jsx` mounts the React application.
- `frontend/src/App.jsx` renders the login and registration experience, including mode switching, visibility toggles, and client-side validation.
- `frontend/src/index.css` imports Tailwind CSS and applies base styles.
- `frontend/vite.config.js` configures React, Tailwind's Vite plugin, and the local development server.

### Backend

- `backend/app/main.py` creates the FastAPI application, configures local CORS, initializes the database at startup, and registers the account routes and `GET /health`.
- `backend/app/api/accounts.py` implements account creation, listing, retrieval, full replacement, and deletion. It maps missing records to 404 and website uniqueness conflicts to 409.
- `backend/app/api/schemas.py` validates request data and serializes account responses with Pydantic.
- `backend/app/database/session.py` centralizes the SQLite URL, SQLAlchemy engine and request-scoped session dependency, initialization, and connectivity check.
- `backend/app/database/base.py` declares the SQLAlchemy declarative base.
- `backend/app/database/models.py` defines the `Account` table and database constraints.
- `backend/tests/test_accounts_api.py` verifies the CRUD routes, validation, conflicts, empty results, and health response using a temporary database.
- `backend/tests/test_database.py` verifies database initialization, connectivity, persistence, and integrity constraints using temporary database files.
- `backend/requirements.txt` declares FastAPI, Uvicorn, and SQLAlchemy.
- `backend/requirements-dev.txt` adds HTTPX2 for FastAPI's test client.

## Planned boundaries

The following folders are currently empty and reserved for task-driven additions:

- `frontend/src/components/`, `pages/`, `services/`, and `assets/`.
- `backend/app/services/` and `ml/`.
- `docs/` for project documentation.

Planned system capabilities include real authentication, account data ingestion, validated model inference and explanations, and user-facing account prioritization. SQLite persistence currently has no migration framework; there is no auth service, dataset, or model. Add components only when their implementation is in scope.

## Local development

- Frontend: `http://127.0.0.1:5173`
- Backend health: `http://127.0.0.1:8000/health`
- Backend OpenAPI UI: `http://127.0.0.1:8000/docs`

See the root README for setup commands.

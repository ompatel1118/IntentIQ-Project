# IntentIQ Architecture

This document describes the repository as it is currently implemented. Planned elements are identified explicitly and are not working components yet.

## Current system

```text
Browser
  └── React application (Vite development server, port 5173)
        └── Initial page renders the IntentIQ name

Local development client
  └── FastAPI application (Uvicorn, port 8000)
        └── GET /health → JSON service status
```

The frontend and backend run as separate local applications. The API enables CORS for `http://127.0.0.1:5173` and `http://localhost:5173`. There is currently no frontend API service call, authentication, shared configuration, or production CORS configuration.

## Implemented components

### Frontend

- `frontend/src/main.jsx` mounts the React application.
- `frontend/src/App.jsx` renders a minimal IntentIQ landing screen.
- `frontend/src/index.css` imports Tailwind CSS and applies base styles.
- `frontend/vite.config.js` configures React, Tailwind's Vite plugin, and the local development server.

### Backend

- `backend/app/main.py` creates the FastAPI application, configures local CORS, and exposes `GET /health`.
- `backend/requirements.txt` declares FastAPI and Uvicorn.

## Planned boundaries

The following folders are currently empty and reserved for task-driven additions:

- `frontend/src/components/`, `pages/`, `services/`, and `assets/`.
- `backend/app/api/`, `services/`, `ml/`, and `database/`.
- `docs/` for project documentation.

Planned system capabilities include account data ingestion, persistence with SQLite, validated model inference and explanations, and user-facing account prioritization. There is no dataset, model, schema, or business API at present. Add components only when their implementation is in scope.

## Local development

- Frontend: `http://127.0.0.1:5173`
- Backend health: `http://127.0.0.1:8000/health`
- Backend OpenAPI UI: `http://127.0.0.1:8000/docs`

See the root README for setup commands.

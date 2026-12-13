# IntentIQ Contributor Instructions

## Purpose

IntentIQ is a B2B account intelligence platform intended to analyze company data, estimate purchase likelihood, explain estimates, and help teams prioritize accounts. Implement only the functionality requested for the current task; distinguish planned work from working features.

## Approved technology stack

- Frontend: React, Vite, Tailwind CSS, Recharts, Framer Motion.
- Backend: Python, FastAPI, Uvicorn.
- Database: SQLite through SQLAlchemy.
- Data science: Pandas, NumPy, scikit-learn, Joblib.
- Three.js is optional only when a meaningful 3D visualization is justified.

Use only what the task needs. Do not add dependencies without a clear feature requirement and approval in the task context. Avoid duplicate libraries and unnecessary APIs.

## Responsibilities and boundaries

- `frontend/` owns rendering, interaction, and calls to backend services. It must not fabricate account analytics or predictions.
- `backend/` owns API behavior, validation, business services, and coordination with data and model layers.
- `backend/app/database/` owns SQLite configuration, sessions, schema, and persistence boundaries through SQLAlchemy; `backend/app/ml/` owns model-related code; services coordinate domain logic; API modules expose HTTP behavior.
- Keep secrets and private datasets out of source control. Never place credentials in frontend code.
- Do not introduce database or model functionality until a task requires it.

## Coding conventions

- Prefer small, readable modules and clear names.
- Follow existing formatting and patterns in the touched area.
- Keep components focused and backend routes thin; move non-trivial domain logic into services.
- Avoid speculative abstractions and unrelated refactors.

## Data integrity and ML integrity

- Never invent, silently alter, or misrepresent source data.
- Keep source, transformations, missing-value handling, and derived values traceable.
- Never label placeholder logic or fabricated values as real ML predictions or analytics.
- Document model training data, target, validation, limitations, and explanation approach when ML is implemented.
- Treat account and customer data as sensitive; minimize collection and prevent accidental logging or committing.

## API guidelines

- Use explicit HTTP methods, clear resource-oriented paths, request/response schemas, and appropriate status codes.
- Validate inputs at API boundaries and return predictable error responses.
- Keep CORS limited to required origins; do not use permissive production settings by default.
- Update API documentation when behavior changes.

## UI, UX, and animation

- Use the Midnight AI palette: navy, indigo, violet, and electric blue, with readable contrast and enterprise-appropriate hierarchy.
- Favor clear, useful interactions over decoration. Animations must not obscure readable information and should reflect real application state or data.
- Upload and processing progress must reflect actual progress; do not show fake activity.
- Follow supplied user references for pages when provided. Do not build unrelated screens.
- Use Three.js only for a justified 3D visualization.

## Testing and review

- Run the relevant existing build, checks, and tests for changed modules; report commands and results accurately.
- Review changed files and check for generated artifacts, secrets, and unrelated edits before committing.
- Do not claim a check passed unless it ran successfully. Do not add tests unrelated to the task.

## Git and documentation

- Use concise commit messages that describe the completed change (for example, `feat: add account health endpoint`).
- Complete one development task, run relevant checks, review changed files, update documentation, then commit verified work and push only when explicitly authorized and the remote is available.
- Never automatically push untested or incomplete work.
- Keep README and architecture docs aligned with implemented behavior; mark planned work as planned.

## Security

- Never commit credentials, tokens, passwords, private customer data, local environment files, virtual environments, generated model binaries, or build output.
- Use environment variables or an approved secret store for runtime secrets; provide safe examples only.
- Inspect ignore rules and repository status before staging. Stage intended files explicitly when practical.

## Task scope

- One prompt equals one development task.
- Inspect the relevant code and repository state before implementing.
- Do not modify unrelated files. Preserve existing working code and avoid unnecessary files or architecture.

# MediSphere AI

MediSphere AI is a portfolio demonstration of a healthcare information and general wellness assistant. One FastAPI service serves the HTML/CSS/JavaScript frontend and the API from the same origin. The application uses PostgreSQL for account-owned conversations, JWT authentication, and the Groq API for assistant responses.

This is a learning project, not a clinical service. It does not diagnose or prescribe treatment, has not been clinically validated, and must not be used for emergencies or real patient records.

## Live Demo

**Website:** [MediSphere AI](https://medisphere-ai-x8gg.onrender.com)

> Note: The application is hosted on Render's Free tier.
> The initial request may take 50 seconds or more due to a cold start.

## Features

- Responsive landing, authentication, and chatbot pages.
- Argon2 password hashing and JWT bearer authentication.
- User-owned conversation and message history with bounded pagination.
- Groq-generated replies using `openai/gpt-oss-120b` and a general healthcare safety prompt.
- Markdown rendered with locally vendored Marked and sanitized by DOMPurify with a restricted tag/attribute policy. Remote images are not allowed.
- Profile settings dialog with temporary in-memory prototype fields; it does not write to the API or browser storage.
- Safe validation/error responses and metadata-only provider diagnostics.

## Architecture

```mermaid
flowchart LR
  Browser[Browser: HTML, CSS, JavaScript] -->|Same-origin HTTPS + bearer token| App[FastAPI on Render: pages + API]
  App -->|SQLAlchemy / psycopg 3| DB[(PostgreSQL on Neon)]
  App -->|Prompt + bounded history| Groq[Groq API]
  App -. controlled one-off schema change .-> Alembic[Alembic migrations]
```

## Project structure

```text
MediSphere_AI/
├── frontend/
│   ├── index.html, auth.html, chat.html
│   ├── css/                 # Shared, auth, chat, and local font styles
│   ├── js/                  # API, auth, chat, and profile interactions
│   ├── vendor/              # Versioned Marked/DOMPurify plus licenses
│   └── tests/               # Node built-in test runner
├── backend/
│   ├── app/api/              # Health, auth, users, conversations, messages
│   ├── app/core/             # Settings, security, prompts, limits, locks
│   ├── app/db/               # SQLAlchemy Base and synchronous sessions
│   ├── app/models/           # User, Conversation, Message
│   ├── app/repositories/     # Ownership-scoped SQLAlchemy operations
│   ├── app/schemas/          # Pydantic request/response schemas
│   ├── app/services/         # Chat transaction orchestration and Groq client
│   ├── alembic.ini           # Alembic configuration
│   ├── alembic/versions/     # Versioned migrations
│   ├── tests/                # Pytest with isolated SQLite/mocks
│   └── .env.example          # Placeholder configuration only
├── render.yaml              # Single full-stack Render service
└── .gitignore
```

## API summary

Protected API endpoints require `Authorization: Bearer <access token>`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/` | Landing page |
| `GET` | `/auth.html` | Login and registration page |
| `GET` | `/chat.html` | Chat workspace |
| `GET` | `/api/v1/health` | Process health (does not probe PostgreSQL or Groq) |
| `POST` | `/api/v1/users` | Register an account; returns `201` |
| `POST` | `/api/v1/auth/login` | OAuth2 form login; returns a bearer token |
| `GET` | `/api/v1/users/me` | Current authenticated user's safe profile |
| `POST` | `/api/v1/conversations` | Create a conversation |
| `GET` | `/api/v1/conversations` | List the current user's conversations |
| `GET` | `/api/v1/conversations/{id}` | Read an owned conversation |
| `PATCH` | `/api/v1/conversations/{id}` | Rename an owned conversation |
| `DELETE` | `/api/v1/conversations/{id}` | Delete an owned conversation and its messages |
| `GET` | `/api/v1/conversations/{id}/messages` | Read chronological message history |
| `POST` | `/api/v1/conversations/{id}/messages` | Generate and persist a turn; returns `201` |

Conversation and message access is scoped to the authenticated owner. The AI send endpoint stores both sides of a successful turn atomically; failed provider responses are not saved as partial turns.

## Local setup (Windows PowerShell)

Prerequisites: Python, PostgreSQL, and Node.js for frontend tests. Run from the repository root:

```powershell
cd D:\MediSphere_AI
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install --upgrade pip
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Edit `backend/.env` locally. Use a PostgreSQL connection URL with `postgresql+psycopg` (or a standard PostgreSQL URL, which is normalized to psycopg 3). Generate a fresh JWT secret locally and place it in the local `.env`; do not commit it. Set `GROQ_API_KEY` only in the backend environment when using Groq. The app can start without a Groq key, but AI requests will return a sanitized unavailable response. Never put API credentials in frontend files.

### Database migrations

Confirm that the configured URL points to the intended development database before applying schema changes. From the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
.\backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
```

Migrations are explicit and are not run during application import or startup. Review the target database and migration history before applying them.

### Start the application

The single FastAPI server serves the frontend and API. From the repository root:

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

Open `http://127.0.0.1:8000/`. The authentication page is `/auth.html`, the chat workspace is `/chat.html`, Swagger UI is `/docs`, and health is `/api/v1/health`. A separate static frontend is unnecessary. For split-origin local development, put a development proxy in front of the API; the default single-server setup requires no CORS configuration.

### Tests and syntax checks

```powershell
cd D:\MediSphere_AI\backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m compileall -q app tests alembic

cd D:\MediSphere_AI\frontend
node --test tests/*.test.cjs
Get-ChildItem .\js\*.js | ForEach-Object { node --check $_.FullName }
```

Tests use isolated SQLite sessions and mocked Groq responses. They do not need real AI calls or production data.

## Render and Neon deployment preparation

`render.yaml` defines one Render web service from the repository root. It installs `backend/requirements.txt`, starts FastAPI with `backend` as the import directory, binds to `0.0.0.0:$PORT`, and uses one worker. The same service delivers frontend pages, public static assets, API routes, Swagger, and the health check. No frontend build step, separate web host, or production CORS origin is needed.

Set these secret/configuration values in Render's environment settings (not in YAML or source):

- `DATABASE_URL`: Neon PostgreSQL URL with TLS (`sslmode=require` or stronger) and psycopg 3 compatibility.
- `JWT_SECRET`: strong random secret of at least 32 bytes.
- `GROQ_API_KEY`: Groq key; keep it server-side.

Other values have defaults in [backend/app/core/config.py](backend/app/core/config.py) and can be adjusted in Render if needed. `FRONTEND_ORIGIN` is not needed by the shipped same-origin frontend; it remains an optional explicit CORS setting for separately hosted development clients. Review current service plans, prices, retention terms, model availability, and provider data policies before deployment; this project does not create cloud resources.

Render health checks use `/api/v1/health`, which reports process responsiveness only. The Render start command does not run migrations. For a free Render service, run migrations once from a trusted local checkout against the fresh Neon database before releasing code; free Render web services do not provide shell access or one-off jobs. Set `DATABASE_URL` in `backend/.env` to the Neon TLS connection string, verify the target, and run from the repository root:

```powershell
python -m alembic -c backend/alembic.ini current
python -m alembic -c backend/alembic.ini upgrade head
```

Never run migrations concurrently from application workers. Keep a single worker while request limits and conversation locks are process-local. The server disables automatic proxy-header trust so the rate limiter does not accept client-supplied forwarding headers.

## Security and privacy

- Passwords are Argon2-hashed. JWT claims contain an account subject and time claims, not passwords or profile details.
- The frontend keeps the short-lived bearer token in `sessionStorage`. JavaScript can read it, so an XSS flaw could steal it. A production system should consider secure, HttpOnly, SameSite cookies with CSRF protection.
- Marked `18.4.0` and DOMPurify `3.5.1` are locally vendored with upstream license notices, recorded hashes, and SRI metadata. DOMPurify is defense in depth, not a guarantee.
- Rate limits use process-local memory: login 10 per 60 seconds, registration 5 per hour, AI sends 10 per 60 seconds per authenticated user. Login/registration use the socket peer IP; forwarded headers are not trusted. Behind Render's reverse proxy, multiple visitors may appear to share that peer address, so login/registration limits can aggregate across visitors. This avoids trusting spoofable forwarding headers but can be restrictive; a larger deployment needs proxy-aware client identity plus centralized rate limiting. Limits reset on restart and are not shared across instances.
- Conversation locks prevent concurrent generation for the same conversation in one process only. They do not coordinate across workers or instances.
- Production frontend/API traffic is same-origin, so CORS is disabled unless explicitly configured. Development enables only the explicit localhost origins. Cross-origin cookies are not enabled.
- Provider diagnostics log allowlisted metadata, not message text, raw provider bodies, or credentials.
- The initial privacy acknowledgment is only an in-memory frontend interaction gate and can be bypassed by direct API calls. Conversation content is stored in PostgreSQL and relevant history plus a new question is sent to Groq, a third-party provider. Users should not submit identifying or sensitive medical data.
- The local PostgreSQL role password and JWT signing secret were shared during development. Rotate both before publishing or deploying. Changing `JWT_SECRET` invalidates existing access tokens. Rotate the Groq key too if it was shared outside its secret store.
- The project makes no HIPAA, clinical validation, certification, or patient-record suitability claim. AI responses may be incomplete or wrong; for possible emergencies seek immediate local emergency assistance.

## GitHub publication checklist

Before publishing:

1. Rotate previously shared credentials and verify the local database connection.
2. After `git init`, verify `backend/.env` is ignored and `backend/.env.example` is eligible for tracking with `git check-ignore`.
3. Review intended files, including `backend/alembic.ini`, migrations, frontend vendor licenses, `render.yaml`, and both READMEs.
4. Exclude `.env`, virtual environments, caches, database dumps, logs, temporary files, and generated credentials.
5. Inspect the staged file list and scan staged contents for secrets before committing.

The Render YAML defines a service but does not create a repository, remote, commit, or deployment.

## Third-party frontend notices

- Marked `18.4.0`: [license](frontend/vendor/MARKED-LICENSE.txt).
- DOMPurify `3.5.1`: [license](frontend/vendor/DOMPURIFY-LICENSE.txt).
- Source artifacts and hashes: [vendor README](frontend/vendor/README.md).

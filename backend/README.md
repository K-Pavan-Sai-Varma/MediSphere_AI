# MediSphere AI backend

This FastAPI application also serves the sibling `frontend/` pages and public assets, so local development and Render use a single same-origin web service. The full project architecture, environment variables, security/privacy notes, Neon configuration, and Render deployment steps are in the [root README](../README.md).

## Local development (Windows PowerShell)

Run from `D:\MediSphere_AI` after setting up `backend/.venv` and `backend/.env`:

```powershell
.\backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
```

The landing page is `http://127.0.0.1:8000/`, the login/registration page is `/auth.html`, the chat page is `/chat.html`, Swagger is `/docs`, and process health is `/api/v1/health`.

Run tests and compilation checks from the same root:

```powershell
.\backend\.venv\Scripts\python.exe -m pytest backend/tests
.\backend\.venv\Scripts\python.exe -m compileall -q backend/app backend/tests backend/alembic
```

Migrations use the checked-in configuration and run only as an explicit step:

```powershell
.\backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini current
.\backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
```

Confirm the target database before applying schema changes. The server never creates or migrates tables during startup. Keep the actual `.env` local; `.env.example` contains placeholders only.

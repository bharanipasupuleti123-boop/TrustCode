# Deployment guide

TrustCode's frontend and API deploy separately. The existing frontend project
is intended for Netlify. The backend URL currently referenced by the repository
is `https://trustcode-backend-gtuf.onrender.com`; public reachability and live
configuration were not verifiable from the review environment. No provider
credentials or production settings were changed.

## Netlify frontend

Use the existing Netlify project and domain:

| Setting | Value |
|---|---|
| Base directory | `frontend` |
| Build command | `npm run build` |
| Publish directory | `dist` (relative to `frontend`) |
| Environment variable | `VITE_API_BASE_URL=https://trustcode-backend-gtuf.onrender.com/api/v1` |

Netlify can install from `frontend/package-lock.json`; if install and build
are entered as one command, use `npm ci && npm run build`. The Vite output is a
root-path site. `frontend/public/_redirects` contains `/* /index.html 200`,
which Vite copies to `dist/_redirects` for React Router refreshes. Set
`VITE_API_BASE_URL` in Netlify's build environment and trigger a new build after
changing it. The value is public browser configuration. Do not add tokens or
secrets to any `VITE_*` variable.

## FastAPI backend on Render

For the existing repository-root service, the current configuration expected
by the project is:

```text
Root Directory: .
Build Command: pip install -r backend/requirements.txt
Start Command: uvicorn backend.api.app:app --host 0.0.0.0 --port $PORT
Health Check Path: /api/v1/health
```

`backend/requirements.txt` is the sole backend requirements file. The
application does not read `.env` files or read `PORT` directly; the platform
passes `PORT` to Uvicorn through the start command. Uvicorn handles ASGI
startup and shutdown. The app currently has no persistent startup resources or
database migrations.

## Environment variables

Copy applicable values from the root [`.env.example`](../.env.example) into
the backend provider's environment settings. Do not commit real values.

| Variable | Default / range | Purpose |
|---|---|---|
| `TRUSTCODE_API_TOKEN` | unset; at least 32 non-whitespace characters when set | Optional shared bearer token for API routes except public health routes. For public use, configure it as a backend secret and have users enter it in the frontend. |
| `TRUSTCODE_CORS_ORIGINS` | Netlify, old Render frontend, localhost and 127.0.0.1 dev origins | Comma-separated exact browser origins. Set only the deployed Netlify origin(s) in production. Wildcards are rejected. |
| `TRUSTCODE_MAX_REQUEST_BYTES` | `2500000`; 1 to 25000000 | Request body cap in bytes. |
| `TRUSTCODE_MAX_VERIFICATIONS_PER_MINUTE` | `30`; 1 to 600 | Process-local verification request limit. |
| `TRUSTCODE_MAX_CONCURRENT_VERIFICATIONS` | `2`; 1 to 8 | Process-local in-flight verification limit. |
| `TRUSTCODE_REPORT_DIR` | `./trustcode-reports` | Local report storage directory. |
| `VITE_API_BASE_URL` | Frontend dev example is localhost | Set only in the frontend build environment, including `/api/v1`. It is not a backend secret. |
| `PORT` | supplied by the host | Read by Uvicorn via the start command, not by TrustCode. |

Test and Bandit timeouts are request configuration (`test_timeout`, default 5
seconds and maximum 30; `security_timeout`, default 30 and maximum 120). The
worker has a fixed 120-second aggregate functional execution budget and
hard-coded resource limits. There is no worker-resource environment variable
or separate worker service configuration in this repository. Do not document
or set invented `FRONTEND_ORIGINS` or worker setting names.

## CORS and authentication

For the default Netlify domain, a production-only backend value is:

```text
TRUSTCODE_CORS_ORIGINS=https://trustcode.netlify.app
```

Add any custom production frontend domains as complete origins (scheme and
host), and remove localhost values in production. CORS allows only configured
origins, `GET` and `POST` methods, and `Content-Type` / `Authorization`
headers; credentialed CORS is disabled. Browser preflight is handled by the
ASGI CORS middleware. CORS is not authentication. If the API token is enabled,
the frontend supports an in-memory bearer token entry; health checks remain
public. The current token is shared across users and does not provide per-user
identity, quotas, or roles.

## Execution worker and hosting requirements

Submitted Python is untrusted. The API must not execute it in-process. The
implemented worker enables execution only on Linux when Bubblewrap, expected
runtime paths, a non-root host account, and a successful namespace/write probe
are present. It isolates user, mount, PID, network, IPC, and UTS namespaces,
uses a restricted filesystem/environment, and applies per-worker limits and
timeouts. The API fails closed when the probe is unavailable and reports test
cases as `NOT_RUN` / `NOT_EXECUTED`.

Do not infer that an ordinary Render web service supports these requirements.
Confirm `GET /api/v1/health` on the actual host and require
`code_execution.operational: true` before representing functional execution as
available. If it is false, leave execution disabled and keep only non-execution
analysis features available. Even a successful probe is not a proof against
kernel escapes. There is no custom seccomp profile or aggregate cgroup quota;
the security document recommends a separately managed sandbox or microVM for
higher-risk public execution.

## Reports and scaling

There is no database and no upload route. Temporary source is removed after a
run. JSON and HTML reports can contain user source excerpts and test output;
they are stored locally, unencrypted, and the app prunes the directory to 100
recent report pairs. Use persistent storage if reports must survive deploys,
restrict directory access, and define retention/deletion rules. Analysis
lookup and rate/concurrency state are process-local. Multiple instances do not
share analysis state or quotas. Add proxy-level request limits and a shared
rate limiter if scaling beyond one process.

## Local run

From the repository root in PowerShell:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m uvicorn backend.api.app:app --reload --host 127.0.0.1 --port 8000
```

In a second PowerShell terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Local API docs are at `http://127.0.0.1:8000/docs`, and the frontend is at
`http://localhost:5173`.

## Deployment checklist

- [ ] Build backend dependencies from `backend/requirements.txt` in a clean
  host environment and run dependency audits.
- [ ] Set the exact production CORS origin and a strong backend bearer token.
- [ ] Deploy/rebuild Netlify with `VITE_API_BASE_URL` including `/api/v1`.
- [ ] Confirm `/api/v1/health` from the deployed frontend origin.
- [ ] Verify the actual host is non-root Linux and check sandbox probe status.
- [ ] If the sandbox is unavailable, verify test cases remain `NOT_RUN` and
  state that production execution is disabled.
- [ ] Run valid and invalid API requests through the deployed frontend and
  inspect generated report links/downloads.
- [ ] Confirm report persistence, access policy, retention, HTTPS, proxy request
  limits, and browser security headers with the selected providers.

The public Render health endpoint and deployed Netlify integration were not
verified in this environment, so the checks above remain deployment actions.

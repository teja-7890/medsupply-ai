# Security policy

MedSupply is a decision-support prototype that runs on **simulated data only**. It stores no patient data,
no personal data and no secrets.

## Reporting a vulnerability

Please open a private security advisory on this repository (Security tab → "Report a vulnerability")
rather than a public issue. Include steps to reproduce and the affected endpoint or file.

## Controls in place

| Area | Control | Where |
| --- | --- | --- |
| Input validation | Pydantic models reject unknown fields; numbers range-checked; codes pattern-checked and must exist; lists and text length-limited | `backend/app/schemas.py`, `backend/app/api/context.py` |
| Authorisation | Optional bearer token (`API_TOKEN`) on every state-changing endpoint, compared in constant time; a facility in-charge may only decide on their own facility's recommendations | `backend/app/api/auth.py`, `backend/app/api/routes_actions.py` |
| Abuse protection | Per-client rate limit on write endpoints, keyed on an address a client cannot forge (only `TRUSTED_PROXY_HOPS` proxies are believed); request bodies over 16 KB rejected (HTTP 413) | `backend/app/security.py` |
| Browser hardening | Content-Security-Policy without `unsafe-inline` (the `/docs` page alone may load Swagger UI's CDN and one inline script identified by its SHA-256 hash), HSTS, X-Frame-Options, X-Content-Type-Options, Referrer-Policy, Permissions-Policy, CORP/COOP | `backend/app/security.py`, `backend/app/main.py` |
| CORS | Only the origins listed in `ALLOWED_ORIGINS`; production is same-origin | `backend/app/config.py` |
| File serving | Path traversal blocked: resolved paths must stay inside the built frontend folder | `backend/app/security.py` |
| Exports | CSV cells that a spreadsheet would execute as formulas are neutralised (CWE-1236) | `backend/app/api/exports.py` |
| Errors | Generic error message to clients; details logged server-side only | `backend/app/main.py` |
| Container | Runs as an unprivileged user from base images pinned to exact releases; health check; no secrets baked in | `Dockerfile` |
| Supply chain | Python dependencies hash-locked (`--require-hashes`), `pip-audit` and `npm audit` in CI (0 known vulnerabilities), npm lifecycle scripts disabled in the image build, `ruff` flake8-bandit security rules | `backend/requirements*.txt`, `.github/workflows/ci.yml`, `Dockerfile` |

## Configuration for a real deployment

| Variable | Recommended production value |
| --- | --- |
| `API_TOKEN` | A long random secret, provided by the platform's secret store |
| `ENABLE_RESET` | `false` |
| `ALLOWED_ORIGINS` | Empty (same-origin) or your exact front-end origin |
| `RATE_LIMIT_PER_MINUTE` | Tune to expected traffic |
| `TRUSTED_PROXY_HOPS` | The number of reverse proxies in front of the app (`1` behind a single load balancer) |

The "Viewing as" role selector personalises the interface; it is **not** an authentication mechanism.
In production the role would come from the signed-in identity (e.g. the organisation's SSO).

<div align="center">

# Ovelo – Farm & Trade

<img src="frontend/public/brand/ovelo-logo-full.png" alt="Ovelo – Farm & Trade" width="360">

**Mobile-first poultry farm management and agricultural trade platform.**

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=black)
![TypeScript](https://img.shields.io/badge/TypeScript-Vite-3178C6?logo=typescript&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-15%2B-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-compose-2496ED?logo=docker&logoColor=white)

</div>

Ovelo is a mobile-first poultry farm management and agricultural trade platform. It covers:

- **Farm records:** farms, sheds, batches (company/contract and independent), daily operations, health, workers, tasks, maintenance and inventory.
- **Money:** finance and a deterministic profit engine.
- **Smart features:** analytics, IoT sensors, alerts, and an AI layer for voice entry, insights and the farm assistant.
- **Marketplace:** an order state machine, payments by external reference, a transaction ledger, reviews, disputes and verification.
- **Platform:** admin console, audit log, notifications and offline sync.

The data model is not tied to poultry, so it can grow into broader agriculture.

## Screenshots

| Farm owner dashboard | Worker dashboard |
|---|---|
| ![Farm owner dashboard](docs/screenshots/rebrand-dashboard-sidebar-open.jpg) | ![Worker dashboard](docs/screenshots/after-worker.png) |

| Sign in | Worker on mobile |
|---|---|
| ![Sign in](docs/screenshots/rebrand-login.jpg) | <img src="docs/screenshots/after-worker-phone.jpg" alt="Worker on mobile" width="260"> |

More screens are in [`docs/screenshots/`](docs/screenshots/), and brand assets (logo, icon, brand identity PDF) are in [`docs/brand/`](docs/brand/).

## Roles

Ovelo is role-based. Each role gets its own dashboard and navigation, and every permission is checked on the server.

| Role | How it is granted |
|---|---|
| Farm owner, Buyer, Seller, Veterinarian | Chosen at sign-up |
| Farm worker | Chosen at sign-up, then added to a farm by its owner (People → Add member, optionally limited to certain sheds) or hired through **Find work** |
| Farm manager | Granted by a farm owner when adding an existing account to a farm |
| Admin | `python -m app.cli create-admin` or by another admin |

Sign-in supports email or phone with a password, or Google. Sessions use a short-lived JWT access token and a rotating refresh token per device.

---

## Architecture

```
Browser (React SPA, mobile-first; offline queue in localStorage)
   │  HTTPS, JSON, Bearer JWT
   ▼
FastAPI  /api/v1/*   ── auth, RBAC and farm/shed-level authorization on every endpoint
   │        ├─ services/   deterministic business logic (profit, settlements, inventory, orders, alerts)
   │        ├─ ai/         voice parsing, insights, assistant; LLM provider is pluggable and optional
   │        └─ payments    provider abstraction (manual | sandbox); stores references only
   ▼
PostgreSQL  (single source of truth: 66 tables, FKs, CHECKs, partial unique indexes, optimistic locking)
   ▲
Sensors / gateways  →  POST /api/v1/iot/ingest  (per-device key)  →  rules → alerts
```

| Path | Contents |
|---|---|
| `backend/app/models/` | SQLAlchemy models by domain: identity, farm, company, operations, health, workforce, maintenance, inventory, finance, marketplace, IoT, platform, AI |
| `backend/migrations/` | Alembic migrations (schema, RBAC seed, append-only audit trigger) |
| `backend/app/api/v1/` | Versioned routers |
| `backend/app/services/` | Profit and settlement engine, inventory, order state machine, payments, alerts, notifications, storage, audit |
| `backend/app/ai/` | Provider abstraction (`none` / `anthropic`), voice → structured data, statistical insights and forecasts, farm assistant |
| `backend/app/workers/` | Background jobs (`alerts`, `insights`) for cron or a process manager |
| `backend/tests/` | pytest suite (96 tests) against a real PostgreSQL test database |
| `frontend/src/` | React 19 + TypeScript + Vite. Pages, components, i18n catalogue (`i18n/en.json`), API client and offline queue |

### Design rules the code enforces

- **No fake data.** Nothing is seeded except roles and permissions. Every module shows an empty state until real records exist.
- **Data categories stay separate.** Every number is labelled as *actual*, *estimated*, *forecast*, *scenario* or *AI interpretation*. AI output is stored in `ai_insights` and never overwrites farm records.
- **Money is deterministic.** Totals, profit, FCR and settlements are calculated in Python/SQL with `Decimal`. An LLM never calculates money.
  - Company batches: growing payment + incentives − deductions = net settlement.
  - Independent batches: revenue − actual costs = profit or loss.
- **Ovelo never holds money.** There is no wallet. Payments go through an external provider (or are made directly between buyer and seller). Ovelo stores only the reference, status and amount.
- **Retries never create duplicates.** These operations are idempotent:
  - Orders and payments use an `Idempotency-Key` header.
  - Daily records and offline sync use `client_ref`.
  - Payment webhooks are de-duplicated by event id.
  - Ledger rows are unique per order line.
- **Security is enforced on the server.** Every protected endpoint checks the role, farm membership and shed scope on the server. The frontend's role checks only shape navigation.
- **Audit log.** The audit log is append-only: a database trigger blocks UPDATE and DELETE.
- **AI is decision support.** The assistant answers only from authorized records and replies "Data unavailable." when there is nothing to answer from. Voice input always goes through a confirmation screen before anything is saved. Diagnoses are recorded only when a veterinarian enters them.

---

## Tech stack

- **Backend:** Python 3.13, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2, psycopg 3, PyJWT, bcrypt.
- **Database:** PostgreSQL 15 or newer (developed on 17).
- **Frontend:** React 19, TypeScript, Vite, TanStack Query, React Router. Charts are hand-written SVG and the CSS is hand-written, so there are no UI-kit dependencies.
- **Optional AI:** Anthropic Claude (`claude-opus-5-5`) behind `AI_PROVIDER=anthropic`. With the default `AI_PROVIDER=none`, every feature still works using deterministic logic.

---

## Local setup (without Docker)

### 1. PostgreSQL

Create a role and two databases. The test suite wipes the test database on every run.

```sql
CREATE ROLE ovelo LOGIN PASSWORD 'choose-a-password';
CREATE DATABASE ovelo OWNER ovelo;
CREATE DATABASE ovelo_test OWNER ovelo;
```

### 2. Backend

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env            # then edit DATABASE_URL, TEST_DATABASE_URL, SECRET_KEY
alembic upgrade head              # create all tables
python -m app.cli create-admin --name "Your Name" --email you@example.com   # prompts for a password
uvicorn app.main:app --reload --port 8000
```

The API docs are at http://localhost:8000/api/docs.

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev                        # http://localhost:5173 (proxies /api to :8000)
```

Open http://localhost:5173 and register. Choose **Farm owner** to manage farms, or **Buyer** / **Seller** for the marketplace.

### Optional: AI provider

```powershell
ant auth login                     # or set ANTHROPIC_API_KEY / AI_API_KEY
# backend/.env
AI_PROVIDER=anthropic
```

The model only rephrases or summarises facts the backend has already computed. A guard rejects any reply that introduces numbers that aren't in the verified data.

---

### Optional: Google sign-in

1. In [Google Cloud Console](https://console.cloud.google.com/) → **APIs & Services → Credentials**, create an
   **OAuth client ID** of type **Web application** (set up the OAuth consent screen first if asked).
2. Under **Authorised JavaScript origins** add every address you open the app from, e.g.
   `http://localhost:5173` and your production `https://` domain. (Google does not allow plain-`http` LAN IPs
   such as `http://192.168.1.101:5173`, so on a phone over Wi-Fi use email/phone sign-in, or an https address.)
3. Put the client ID in `backend/.env`: `GOOGLE_CLIENT_ID=1234-abc.apps.googleusercontent.com` and restart the backend.

Only the public client ID is needed; no client secret. The backend verifies Google's signed ID token
(signature, audience, issuer, expiry, verified email). A Google account with the same email as an existing
Ovelo account is linked to it; a new Google user picks their role(s) on the sign-up page.

## Online database (hosted PostgreSQL)

The app works with any hosted PostgreSQL: Neon, Supabase, AWS RDS, Google Cloud SQL, Render, Railway, etc.
Nothing in the code changes; only `DATABASE_URL`.

1. Create a PostgreSQL database with your provider and pick a region close to your users (e.g. Mumbai `ap-south-1`).
2. Copy its connection URL. Use the **direct** connection (not the "pooled" one) for the steps below; the
   pooled one also works for the running app.
3. Copy your existing data into it (creates all tables first; never deletes or overwrites anything; safe to re-run):
   ```powershell
   cd backend
   .venv\Scripts\python -m app.cli copy-data     # paste the online URL when asked (input is hidden)
   ```
   For a fresh, empty start instead, skip this and run `DATABASE_URL=<online url> alembic upgrade head`.
4. Put the online URL in `backend/.env` as `DATABASE_URL=...` and restart the backend.
5. Check it: `.venv\Scripts\python -m app.cli check-db` should show your provider's host and `Encrypted: yes (SSL)`.

Notes: `postgres://` URLs are accepted as-is; SSL (`sslmode=require`) is added automatically for remote hosts;
connections are health-checked and recycled because hosted databases close idle ones; PgBouncer poolers
(Supabase port 6543, Neon `-pooler` hosts) are detected and prepared statements are switched off for them.
Keep the local database as a backup until you have confirmed the online one, and enable your provider's
automatic backups / point-in-time restore.

## Docker (PostgreSQL + FastAPI + frontend)

```powershell
copy .env.docker.example .env      # set POSTGRES_PASSWORD and SECRET_KEY
docker compose up --build          # http://localhost:8080
docker compose exec backend python -m app.cli create-admin --name "Admin" --email you@example.com
```

The backend container runs `alembic upgrade head` on start. nginx serves the built SPA and proxies `/api` to FastAPI.

---

## Commands

| Task | Command (from `backend/`, venv active) |
|---|---|
| Apply migrations | `alembic upgrade head` |
| New migration after a model change | `alembic revision --autogenerate -m "describe change"` |
| Roll back one migration | `alembic downgrade -1` |
| Run tests | `pytest -q` |
| Evaluate alert rules (cron, e.g. every 15 min) | `python -m app.workers alerts` |
| Regenerate insights and forecasts (cron, e.g. nightly) | `python -m app.workers insights` |
| Create an admin | `python -m app.cli create-admin --name ... --email ...` |

| Task | Command (from `frontend/`) |
|---|---|
| Dev server | `npm run dev` |
| Type-check | `npm run typecheck` |
| Production build | `npm run build` (output in `dist/`) |

The tests cover:
- authentication and RBAC;
- farm, shed and shed-scope authorization;
- migrations and database constraints, including the append-only audit log;
- farms, sheds, batches, daily operations and offline-sync idempotency;
- inventory with no negative stock;
- tasks and maintenance;
- alerts and their de-duplication;
- profit and settlement maths;
- the full marketplace order flow, overselling, payment idempotency, webhook signatures, disputes and refunds;
- AI permission boundaries and "Data unavailable.";
- IoT ingestion and sensor-offline alerts;
- admin "View as role" and "Log in as user": scoping, expiry, audit and blocked actions.

---

## Admin testing tools: "View as role" and "Log in as user"

One admin account can open every role's screens without extra emails or test users.

**1. Create the admin** (once). The admin signs in normally afterwards: email/phone + password, or Google.

```powershell
cd backend
python -m app.cli create-admin --name "Your Name" --email you@example.com   # prompts for a password (min 10 characters)
```

**2. View as role (preview).** In the top bar, admins see **View as: Admin ▾**. Pick Farm Owner, Farm Manager,
Worker, Veterinarian, Buyer or Seller. For farm roles you then pick any farm, or **No farm** to see the first-time
screens. The app reloads with exactly that role's sidebar, dashboard and pages. An amber bar shows
"Viewing as Seller · Exit"; Exit returns to the admin view instantly.

- The browser sends `X-Ovelo-View-As` (and `X-Ovelo-View-Farm`). The server honours them **only** when the signed-in
  token belongs to an admin; for everyone else they are ignored. They only ever narrow access: the admin gets that
  role's permissions and, for farm roles, that role's rights on the one farm picked.
- Previews use the admin's own account, so a preview can't record worker check-ins (that would create a worker profile
  for the admin). Use "Log in as" on a real worker for that.

**3. Log in as user.** On **Admin → Users**, each non-admin user has **Log in as**, with an optional reason. It starts a
support session for that user, shown as "Logged in as Bina (admin: You) · ends in 30 min · Exit".

- The server issues a short-lived access token that names both the user and the admin. No refresh token, and never the
  user's password. The admin's own session stays signed in, and Exit ends the support session at once.
- The token stops working when it expires, when Exit is pressed, when the admin signs out, or when the admin loses the
  admin role. An admin can never log in as another admin.

**Safety**

- Every change (POST/PUT/PATCH/DELETE) made while viewing as a role or logged in as a user is written to the audit log
  as `admin.switched_write`, with the real admin, the effective user and role, the endpoint, the result and the time.
  Starting and ending sessions are logged too (`admin.view_as.*`, `admin.impersonate.*`, with the reason).
- While switched, these are refused: changing password, email or phone; changing account roles; email/phone
  verification; signing out devices; recording a payment as received; sandbox payment simulation.
- The **Test the app** card on the Admin overview has one-click buttons for each role and lists recent sessions.

| Setting (`backend/.env`) | Default | Meaning |
|---|---|---|
| `ADMIN_IMPERSONATION_ENABLED` | on, except when `ENVIRONMENT=production` | Turn both tools on or off. Set `true` to allow them in production. |
| `IMPERSONATION_MINUTES` | `30` | How long a "Log in as" session lasts. |

---

## Using the main features

- **Daily records** (Record page):
  - one-tap mortality buttons [1] [5] [10] [20] [Other];
  - feed, water, temperature/humidity, weight samples, cleaning [Done], birds in/out and photos;
  - **Speak**: say or type "Today 14 birds died in shed two", check the parsed values, then confirm.

  Records made offline are queued and synced exactly once. The Sync page shows each one as pending, synced or failed.
- **Sensors** (Sensors page): register a sensor to get a device key, which is shown only once. Devices send readings with:
  ```
  POST /api/v1/iot/ingest
  X-Device-Key: <key>
  {"readings":[{"metric":"temperature_c","value":31.2,"measured_at":"2026-12-12T08:00:00Z"}]}
  ```
  Ovelo does not prescribe hardware: any device that can make HTTPS requests can send readings.
- **Payments:**
  - `manual`: cash, UPI or bank transfer between buyer and seller. The seller confirms with the reference they received.
  - `sandbox`: a local test provider with signed webhooks.

  A real provider such as Razorpay or Stripe is added by implementing `PaymentProvider` in `app/services/payments.py`.
- **Languages:** UI strings live in `frontend/src/i18n/en.json`. Add `hi.json`, `te.json` and so on with the same keys and register them in `src/i18n/index.tsx`.

---

## Production considerations

- **Secrets and environment:**
  - Set `ENVIRONMENT=production` and a long random `SECRET_KEY`; startup refuses the default key.
  - Database error details are hidden in production.
  - Keep secrets in the platform's secret store, never in git (`.env` is ignored).
- **TLS:** serve over HTTPS, with TLS ending at the load balancer or nginx. Restrict `CORS_ORIGINS` to your domain.
- **Database:**
  - Use managed PostgreSQL with automated daily backups and point-in-time recovery, and test restores regularly.
  - Run `alembic upgrade head` as a deploy step. Never change the schema by hand.
- **File storage:** `STORAGE_BACKEND=local` writes to disk. For multiple instances, implement the storage interface (`app/services/storage.py`) for S3 or GCS with private buckets. Files are always served through access-controlled endpoints.
- **Rate limiting:** the built-in limiter is per process. Behind several workers, put rate limiting at the gateway or use a shared store such as Redis.
- **Background jobs:** schedule `python -m app.workers alerts` and `python -m app.workers insights` with cron, systemd timers or a job runner.
- **Notification channels:** in-app notifications are always on. Email, SMS, WhatsApp and push are provider-ready: implement a channel in `app/services/notifications.py` and set `EMAIL_PROVIDER`, `SMS_PROVIDER` or `PUSH_PROVIDER`.
- **Payments:** use a regulated provider. Verify webhook signatures (`PAYMENT_WEBHOOK_SECRET`) and never store card data.

---

## Project structure

```
.
├── backend/            FastAPI app, Alembic migrations, pytest suite
│   ├── app/            api/v1, models, services, ai, core, db, workers
│   ├── migrations/
│   └── tests/
├── frontend/           React + TypeScript + Vite SPA
│   ├── public/brand/   logos, icons, PWA assets
│   └── src/            pages, components, lib, i18n
├── docs/
│   ├── brand/          logo, icon, brand identity PDF
│   └── screenshots/
├── docker-compose.yml  PostgreSQL + backend + nginx-served frontend
└── .env.docker.example
```

## License

Copyright © 2026 vishruth09. All rights reserved. This is a private project; no license is granted to use, copy or distribute it without permission.


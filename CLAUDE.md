# Ovelo – Farm & Trade

Mobile-first poultry farm management and agricultural trade platform (formerly "Dhaakad"; the folder and some old
names still say Dhakaad/dhaakad). Farm owners run farms, sheds and batches; workers record daily work; vets manage
flock health; buyers and sellers trade on the marketplace; admins run the platform. README.md has the long version.

## Stack and layout

- **Backend:** Python 3.13, FastAPI, SQLAlchemy 2, Alembic, Pydantic 2, psycopg 3, PyJWT, bcrypt. `backend/`
  - `app/api/v1/` routers · `app/models/` · `app/services/` (business logic) · `app/core/` (config, security,
    `permissions.py`) · `app/ai/` (provider `none` | `anthropic`) · `app/workers/` (cron jobs) · `app/cli.py`
  - `migrations/versions/` 0001–0008 (latest: `20261221_0008_buyer_workspace.py`) · `tests/` (pytest, 125 tests)
- **Frontend:** React 19, TypeScript, Vite, TanStack Query, React Router. No UI kit, hand-written CSS and SVG charts. `frontend/src/`
  - `pages/` · `components/` · `lib/` (`api.ts` client, `auth.tsx`, `offline.ts` queue, `switch.ts` View-as) ·
    `i18n/en.json` (all UI text) · `theme.css` (design tokens) · `styles.css`
- **Database:** PostgreSQL. Production is **Neon** (project `orange-lab-98843987`, branch `br-calm-glade-bijvespe`);
  its URL is `DATABASE_URL` in `backend/.env` (never commit it). Tests use a local `TEST_DATABASE_URL` (`dhaakad_test`).
- `scripts/auto-sync.ps1` (GitHub sync) · `docs/brand/`, `docs/screenshots/` · `docker-compose.yml`

## Running it (Windows)

- Dev servers are defined in `.claude/launch.json`: `backend` (uvicorn, port 8000, **no --reload**: restart it
  after backend changes) and `frontend` (Vite, port 5173; proxies `/api` to `VITE_API_PROXY` or :8000). Start them
  with the preview tools, not Bash.
- Backend commands, from `backend/` with `.venv`:
  - Tests: `.venv/Scripts/python -m pytest -q`. Takes about 7 minutes; run it in the background.
  - Migrations: `.venv/Scripts/python -m alembic upgrade head`. This applies to **Neon**: ask the user before running it.
- Frontend: in Bash, first run `export PATH="/c/Program Files/nodejs:$PATH"`. Then:
  - Type check: `npx tsc --noEmit -p .`
  - Tests: `./node_modules/.bin/vitest run`
  - Build: `npm run build`
- The test suite downgrades and re-upgrades the test DB, then truncates tables after each test. Only roles,
  permissions, role_permissions, alembic_version and market_categories are kept. It refuses remote DB URLs.
- UI testing without touching Neon: add temporary `backend-demo` (port 8001, `DATABASE_URL` = test DB) and
  `frontend-demo` (port 5174, `VITE_API_PROXY=http://localhost:8001`) configs, seed via the API, and remove the
  configs afterwards.
- Frontend files use LF line endings. `en.json` is kept sorted (`json.dumps(..., ensure_ascii=False, indent=1)`).

## Roles

Account roles are in `core/permissions.py` and every check happens on the server. Farm access also depends on
`FarmMember` (owner / manager / worker / veterinarian) and an optional shed restriction.

| Role | How granted | Can do |
|---|---|---|
| Farm owner | sign-up | Create farms (several per owner, farm switcher in top bar); everything on own farms incl. finance, members |
| Farm manager | added to a farm by its owner | Operations and management; finance only if `can_view_finance` |
| Farm worker | sign-up, then added by an owner or hired via **Find work** (jobs marketplace) | Own sheds/tasks only: check in/out, tasks, daily entries, issue reports. **Never** finance, prices, profits or other workers' data (backend-enforced) |
| Veterinarian | sign-up; verified by admin (never auto-verified) | Vet workspace for linked farms: health records, consultations, cases |
| Buyer | sign-up | Marketplace, server cart, orders, saved items/suppliers; business buyers verified by admin |
| Seller | sign-up | Listings, sales orders (also can buy) |
| Admin | `python -m app.cli create-admin --name "..." --email ...` (prompts for password, min 10 chars) | All permissions, admin console, moderation, verification, audit log |

## Admin "View as role" and "Log in as user"

- **View as:** top-bar switcher for admins. Choose a role (and a farm, or "No farm" for farm roles). The frontend
  sends `X-Ovelo-View-As` / `X-Ovelo-View-Farm`. `api/deps.py` honours these only for real admins and can only
  narrow access.
- **Log in as:** Admin → Users. Gives a 30-minute access token carrying `imp` (the admin id), with no refresh token.
  An admin can't log in as another admin.
- Writes made while switched are audited as `admin.switched_write`. Password, email, phone, role, verification,
  session and payment-confirmation actions are blocked (`forbid_while_switched`). Switched state lives in
  sessionStorage, with its own offline queue.
- Settings: `ADMIN_IMPERSONATION_ENABLED` (default on, off in production unless set), `IMPERSONATION_MINUTES` (30).
- Code: `api/v1/admin_switch.py`, `api/deps.py`, `frontend/src/lib/switch.ts`, `components/AdminSwitch.tsx`.
  Tests: `tests/test_admin_switch.py`.

## Branding and design rules

- Name: **Ovelo – Farm & Trade**, written with a small gap between "Ovelo" and "Farm & Trade".
- Use the official logo files in `frontend/public/brand/`: `ovelo-logo-full.png`, `ovelo-mark.png`,
  `ovelo-logo-white.png` and the favicons. Never modify or replace the logo or the login showcase image.
- **Do not add the "Everything Connected" tagline anywhere.**
- Colours are taken from the logo and defined in `theme.css`: `--brand-green #0b5e2b`, `--brand-leaf #4a9e1f`,
  `--brand-ink #1c2a22`. The light "Graphite & Lime" styling layer is in `styles.css`. Use tokens, never
  hard-coded colours.
- Font: Plus Jakarta Sans. Lucide icons. The AI assistant is the floating gradient-ring button (`AiFab`), its
  icon unchanged. There is no separate Assistant page.
- The login page uses the editorial split-screen layout with "Welcome back." on one line, and the sign-in logo
  sits at the top left.
- Must work on phones: no horizontal scrolling at 360–390px, comfortable tap targets, and no CSS zoom/transform
  hacks for responsiveness.
- No dummy data, placeholder features or non-working buttons. Every nav item opens a working page; empty states
  explain the next step.

## Key decisions (keep them)

- **Ovelo never holds money:** no wallet or stored value. Payments go through an external provider or directly
  between buyer and seller, and only references are stored. Nothing is marked paid from a frontend click alone.
  No raw card data.
- **No fake data:** only roles, permissions and market categories are seeded. No fabricated numbers, AI insights,
  reviews or verification.
- **Money is deterministic:** Decimal in Python/SQL (`Numeric(14,2)`). An LLM never calculates money. Actual,
  estimated, forecast and AI values stay separate.
- **Security on the server:** role + farm membership + shed scope on every endpoint. Frontend checks only shape
  navigation.
- **Audit log is append-only** (DB trigger). Passwords are hashed. No credentials in localStorage beyond the
  session tokens.
- **Idempotency:** `Idempotency-Key` for orders and payments, `client_ref` for offline records.
- **Notifications:** never claim SMS, email or push delivery unless a provider is configured.
- **Inventory:** the cart is not a stock reservation.
- **Regulated vet medicines:** not freely purchasable.
- **Migrations:** safe and non-destructive. Constraint naming `ck_%(table_name)s_%(constraint_name)s`; use `op.f()`.

## GitHub auto-sync

Every change is committed and pushed to `github.com/vishruth09/ovelo-farm-trade` (`main`) by `scripts/auto-sync.ps1`.
It runs from the Stop hook in `.claude/settings.json` (after each Claude reply) and every 15 minutes (scheduled task
"Ovelo GitHub auto-sync"). The log is `.git\autosync.log`. The script refuses to commit `.env` files or text that
looks like a secret, and never force-pushes. Don't ask before routine commits here, and don't commit manually unless asked.

## Finished

- Auth: email/phone + password, Google sign-in (code done), refresh-token sessions, account menu.
- RBAC. Multi-farm owners with a farm switcher. Sheds and batches, with auto batch codes, breed dropdown and a
  weight calculator.
- Daily operations, health, inventory, tasks, maintenance, finance and profit/settlement engine.
- Analytics, alerts, IoT ingestion, AI assistant (floating), offline sync.
- Owner dashboard (setup checklist, countdowns, attendance, trends).
- Worker dashboard and worker sign-up with a waiting screen.
- Jobs marketplace (post openings, apply, accept → membership).
- Vet module Stage 1 (migration 0007) and Buyer marketplace Stage 1 (migration 0008, applied to Neon).
- Admin console, plus View as / Log in as.
- Rebrand to Ovelo, Graphite & Lime theme, editorial login, header clean-up, Neon production DB.

## Pending

- **Google sign-in needs `GOOGLE_CLIENT_ID`** in `backend/.env`. The user is getting it from Google Cloud.
- The user still has to supply an editorial showcase image for the login page.
- Vet and Buyer modules: only Stage 1 of their full specs is built; later stages are not started.
- Jobs TODO hooks (`TODO(...)` in `api/v1/jobs.py`, `models/jobs.py`): SMS/WhatsApp alerts, map/distance search,
  block/report, verification badges, worker reviews, manager/vet openings.
- Providers not configured: email, SMS, push, real payment provider (the `manual` and `sandbox` providers only),
  AI (`AI_PROVIDER=none` by default).
- The user's own account needs the admin role (`create-admin`) to use the admin tools on Neon.

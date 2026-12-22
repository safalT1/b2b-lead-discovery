# GurkhaLabs LeadBot 🤖

Automated B2B lead discovery tool — finds companies, crawls their websites, extracts public business contacts, scores every lead, and gives your sales team a dashboard to manage the pipeline. Runs on a schedule. No AI or paid API required.

```
Campaign ──► Discover ──► Crawl ──► Extract ──► Enrich ──► Verify ──► Score ──► Dashboard / Export
(define       (OSM /        (website   (emails,    (industry, (MX DNS)  (0–100)   (CRM pipeline,
 target)       Wikidata /    pages)     phones,     tech stack,                    CSV / Excel)
               Geoapify /               socials,    opps)
               Google /                 people)
               manual)
```

---

## 🚀 Quick Start (Local — No Docker Needed)

**Requirements:** Python 3.10+

```bash
# Mac / Linux
./run-local.sh

# Windows
run-local.bat
```

Then open **http://localhost:8000** in your browser.

### Login Credentials

The first start creates one admin account from the `ADMIN_EMAIL` and `ADMIN_PASSWORD` values in
`.env`. Credentials are not stored in the repository, and the default `admin12345` password is
refused when `ENVIRONMENT=production`. If the `users` table already has rows, the existing admin
password is kept.

---

## 📋 Features

| Data Extracted       | How                                                                 |
|----------------------|---------------------------------------------------------------------|
| Company name, address, city, country | schema.org, page meta, discovery source           |
| Emails               | `mailto:` links, Cloudflare-protected, obfuscated `name [at] domain` |
| Phones               | `tel:` links, structured data, normalised to international format   |
| Social profiles      | LinkedIn, Facebook, X/Twitter, Instagram, YouTube, GitHub, TikTok  |
| People & roles       | Team/About pages (e.g. "Ram Thapa, CEO")                           |
| Website status       | live / redirect / parked / error / down / blocked                   |
| Tech stack           | WordPress, Shopify, React, Laravel, 30+ detected                    |
| Sales opportunities  | No HTTPS, slow site, outdated jQuery, no analytics, etc.            |
| Email verification   | Syntax + MX DNS check                                               |
| Lead score 0–100     | Transparent breakdown ("verified email +25, phone +15")             |
| Sales pipeline       | new → contacted → replied → meeting → won/lost/do not contact       |

---

## 🗺️ Discovery Sources

| Source          | Cost         | Notes                                                         |
|-----------------|--------------|---------------------------------------------------------------|
| `osm`           | Free         | OpenStreetMap Overpass — needs a country or city              |
| `wikidata`      | Free         | Open Wikidata SPARQL company registry                         |
| `manual`        | Free         | Paste your own website list (one per line) in the campaign form |
| `geoapify`      | Free tier    | 3,000 req/day free tier — set `GEOAPIFY_API_KEY` in `.env`    |
| `google_places` | Paid/request | Set `GOOGLE_PLACES_API_KEY` in `.env`                         |

---

## ⚡ Performance

The dashboard, campaign list and leads table were built for a local SQLite file. On a remote
Supabase database every query costs a network round trip, so the API now sends fewer, larger
queries and caches the expensive read-only parts:

- **Campaign list:** 2 queries per campaign (44 for 22 campaigns) → 3 queries in total.
- **Dashboard:** statistics are one aggregate row plus one grouped query, the daily trend is a
  single union query, and score buckets / tech counters are cached for 60 s.
- **Leads table:** the row count is returned in the same query as the page, contacts and people
  arrive in one union query, and only the columns the table needs are selected.
- **Short cache:** dashboard statistics for 20 s, dismissed on every write; suppression list and
  signed-in user for 30 s. The top bar badge asks `/api/analytics/live` (one query) instead of the
  full statistics endpoint.
- **Compression:** JSON, CSS and JS responses are gzipped (the leads page drops from ~52 KB to
  ~11 KB) and static files are cached by the browser for 10 minutes.
- **Indexes:** migration `c7a41f0d92be` adds indexes for the lead filters, campaign lead counts and
  run lookups. It only creates indexes — no table, column or row is changed.
- **Frontend:** repeated GET calls are de-duplicated, background refresh stops when the tab is
  hidden, unchanged data is not re-rendered, and skeleton placeholders show while a page loads.

---

## ⚙️ Using the App

1. **Campaigns → New campaign**
   - Set name, country, city, industry, keywords and source
   - Optionally add a cron schedule (e.g. `0 2 * * 1` = every Monday 02:00 UTC)
   - Click **Run now** — progress updates live

2. **Leads**
   - Filter by country, industry, score, website status, has email
   - Click any row for full details: contacts, people, tech stack, activity history
   - Set sales status, assign owner, add notes

3. **Export** — CSV or Excel of any filtered view
4. **Import CSV** — any file with a `website`/`url`/`domain` column
5. **Opt-outs** — add an email or domain; it's suppressed from all future collection and exports

---

## 🔧 Configuration (`.env`)

| Variable             | Default      | Purpose                                                    |
|----------------------|--------------|------------------------------------------------------------|
| `ADMIN_EMAIL`        | —            | Admin login email                                          |
| `ADMIN_PASSWORD`     | —            | Admin login password                                       |
| `SECRET_KEY`         | —            | JWT signing key (32+ chars)                                |
| `DATABASE_URL`       | SQLite       | Set to PostgreSQL URL for production                       |
| `TASK_ALWAYS_EAGER`  | `true`       | Run jobs in-process, no Redis/Celery (local and free Render) |
| `GOOGLE_PLACES_API_KEY` | empty     | Enables Google Places discovery source                     |
| `MAX_PAGES_PER_SITE` | `8`          | Max pages crawled per website                              |
| `PER_DOMAIN_DELAY`   | `1.0`        | Seconds between requests to the same site                  |
| `RESPECT_ROBOTS_TXT` | `true`       | Always keep this on                                        |
| `VERIFY_EMAIL_MX`    | `true`       | DNS mail-server check for every email found                |
| `USE_PLAYWRIGHT`     | `false`      | JS rendering for SPA sites (needs `requirements-optional.txt`) |
| `USER_AGENT`         | GurkhaLabs…  | Bot identifier sent in HTTP headers                        |
| `REFRESH_AFTER_DAYS` | `60`         | Leads older than this are re-crawled automatically         |
| `DIGEST_WEBHOOK_URL` | empty        | Slack/Teams webhook for daily new-lead summary             |

---

## ☁️ Production Deployment (Render + Supabase)

One Render **Web Service** runs the FastAPI API and serves the HTML/CSS/JS frontend from the
same origin. The frontend calls `/api/...` on the same host, so CORS is not needed.

| Component | Where | Purpose |
|-----------|-------|---------|
| `gurkhalabs-leadbot` | Render Web Service (Python, free plan) | FastAPI API, Alembic migrations, frontend files |
| PostgreSQL | Supabase (Session Pooler, port 5432) | All application data |

Redis and Celery are **not** required. With `TASK_ALWAYS_EAGER=true` crawl and discovery jobs run
in background threads inside the API process, and a built-in scheduler replaces Celery Beat.
Add a Celery worker and beat service (paid plan) only if you need jobs to survive service restarts.

### Step-by-Step Deployment

1. **Database:** create a Supabase project, copy the **Session Pooler** URI (port `5432`) and add
   `?sslmode=require`. The backend converts `postgresql://` to `postgresql+psycopg://` itself.
2. **Render:** Dashboard → **New** → **Blueprint** → select `safalT1/b2b-lead-discovery`.
   Render reads [render.yaml](render.yaml) and prompts for the secret values.
3. **Environment variables** (Web Service → Environment):

   | Key | Value |
   |-----|-------|
   | `DATABASE_URL` | Supabase Session Pooler URI with `?sslmode=require` |
   | `ADMIN_EMAIL` | Admin login email |
   | `ADMIN_PASSWORD` | New strong password (not `admin12345`) |
   | `GEOAPIFY_API_KEY` | Optional, enables Geoapify discovery |
   | `GOOGLE_PLACES_API_KEY` | Optional |
   | `DIGEST_WEBHOOK_URL` | Optional Slack/Teams webhook |

   `SECRET_KEY` is generated by Render. `ENVIRONMENT=production`, `TASK_ALWAYS_EAGER=true` and
   `API_WORKERS=1` are set in `render.yaml` — keep those values.
4. **Verify:** open `https://<service>.onrender.com/api/health` and confirm
   `{"status": "ok", "database": true, "mode": "eager"}`, then sign in at
   `https://<service>.onrender.com/`.
5. **Do not run the SQLite-to-PostgreSQL copy script** against a database that already holds data.
   `start-api.sh` runs `alembic upgrade head` on every start, which is safe and idempotent.

> **Production safety checks:** the API refuses to start when `SECRET_KEY` is missing/weak or
> `ADMIN_PASSWORD` is the default. The bootstrap admin is created only when the `users` table is
> empty, so an existing admin account is never overwritten.

> **Free plan note:** the service sleeps after about 15 minutes without traffic. Scheduled
> campaigns and running crawls pause while it sleeps. Upgrade to Starter for always-on operation.

---

## 🐳 Production (Docker)

```bash
cp .env.example .env          # Edit SECRET_KEY, ADMIN_PASSWORD, POSTGRES_PASSWORD
docker compose up -d --build

# Scale crawl workers for more throughput
docker compose up -d --scale worker=3
```

This starts PostgreSQL, Redis, the FastAPI server, Celery crawl workers, and Celery Beat (scheduler).

> ⚠️ Production **refuses to start** with a default or short `SECRET_KEY` or default admin password.
> Put it behind HTTPS (Nginx, Caddy, or Cloudflare) before exposing to the internet.

---

## 🗂️ Project Structure

```
.
├── .github/workflows/
│   └── ci.yml                GitHub Actions CI (pytest + JS syntax check)
├── backend/
│   ├── app/
│   │   ├── main.py           FastAPI app + startup + built-in scheduler (local mode)
│   │   ├── config.py         All settings (env / .env)
│   │   ├── models.py         SQLAlchemy models: campaigns, runs, companies, contacts, opt-outs
│   │   ├── db.py             Database session management
│   │   ├── cache.py          Small TTL cache for expensive read-only queries
│   │   ├── security.py       Auth: bcrypt, JWT, roles
│   │   ├── schemas.py        Pydantic I/O schemas
│   │   ├── api/              REST endpoints (auth, analytics, campaigns, leads, settings, suppression)
│   │   ├── services/         Discovery (OSM, Wikidata, Geoapify, Google, manual), crawler, extract, enrich, verify, scoring, pipeline
│   │   └── worker/           Celery configuration, Beat schedule, Redis health & background tasks
│   ├── scripts/              e2e_check.py & start-api.sh
│   ├── tests/                Automated test suite (fake websites, no internet required)
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── requirements-optional.txt
├── database/
│   ├── migrations/           Alembic database migrations (for PostgreSQL / SQLite)
│   ├── alembic.ini           Alembic configuration
│   ├── README.md             Database setup & migration guide
│   └── leadbot.db            Local SQLite DB (created at runtime, gitignored)
├── frontend/
│   ├── index.html            SaaS workspace shell
│   ├── assets/               Brand logo & static assets
│   ├── css/                  Design tokens, base styles, layout, components (light & dark)
│   └── js/                   Modular ES6 app (views, SVG charts, drawer, export & extraction modals)
├── .dockerignore
├── .editorconfig
├── .env.example              Safe environment template (copy to .env locally)
├── .gitignore
├── docker-compose.yml
├── pyproject.toml
├── README.md
├── run-local.bat
└── run-local.sh
```

---

## 🧪 Development

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r backend/requirements-dev.txt
pytest                                               # All tests, no internet needed
```

**Schema changes:**
```bash
alembic -c database/alembic.ini revision --autogenerate -m "describe your change"
alembic -c database/alembic.ini upgrade head
```

**Swagger API docs:** http://localhost:8000/docs

---

## 🛡️ Responsible Use

LeadBot collects **publicly published business contact information** only:

- Respects `robots.txt` (RFC 9309), crawls politely (1 req/sec per site)
- Identifies itself via the `USER_AGENT` header with a contact email
- Never bypasses CAPTCHAs or logs into sites
- Keeps `source_url` for every data point
- Opt-outs + full lead erasure for GDPR/privacy compliance

> Your outreach must comply with local law: GDPR (EU/UK), CAN-SPAM (US), CASL (Canada), and Nepal's Individual Privacy Act 2075.

---

## 🗺️ Roadmap

- [ ] Local AI (Ollama) for better descriptions and people extraction
- [ ] CRM sync (HubSpot / Zoho / Odoo)
- [ ] Email sequence integration
- [ ] More discovery sources (company registries, OpenCorporates)

---

*Built by GurkhaLabs · Powered by FastAPI, SQLAlchemy, Celery, and OpenStreetMap*

# Campus Lost & Found

A small web app where students report items they **lost** or **found** on campus.
When a new report arrives, the app compares it with open reports of the opposite type
and **suggests possible matches** with a score and the reasons. People confirm or reject
a match themselves; the app never decides ownership on its own.

ESOF401 Software Deployment & Maintenance, final project:
*From Code to Production: Package, Deploy and Observe a Small Application.*

| Phase | Tool |
|---|---|
| Packaging | **Docker** + Docker Compose |
| Deployment (CI/CD) | **GitHub Actions** → image pushed to GitHub Container Registry (GHCR) |
| Monitoring | **Prometheus + Grafana** (dashboard + alert rules) |
| Logging (bonus) | **Grafana Loki**, logs shipped by **Grafana Alloy** |

![Architecture](docs/architecture.png)

**How the data flows:**
- **Code:** `git push` starts GitHub Actions: build → test → package, then the image is pushed to GHCR.
- **Metrics (pull):** Prometheus *pulls* `/metrics` from the app every 5 s. Grafana reads them with PromQL.
- **Logs (push):** the app writes JSON logs to stdout. Alloy reads them from Docker and *pushes* them to Loki. Grafana reads them with LogQL.

---

## Prerequisites

- **Docker Desktop** (or Docker Engine + Compose v2), at least **8 GB RAM**.
- **Python 3.12**, only to run the tests or the traffic script outside Docker.
- **Ports 5000, 9090, 3000, 3100 and 12345** must be free.

## Quick start

```bash
git clone https://github.com/toohat322-hue/Campus-Lost-Found.git
cd Campus-Lost-Found
cp .env.example .env          # then edit STUDENT_INFO and GRAFANA_ADMIN_PASSWORD
docker compose up -d --build  # starts all 5 containers
docker compose ps             # wait until lostfound-app is "(healthy)"
```

| Service | URL | Notes |
|---|---|---|
| App | http://localhost:5000 | web page; demo reports are added on first start |
| Health | http://localhost:5000/health | app + database status |
| Metrics | http://localhost:5000/metrics | Prometheus format |
| Prometheus | http://localhost:9090 | Status → Target health, Alerts |
| Grafana | http://localhost:3000 | user `admin`, password from `.env`; dashboard "Campus Lost & Found" |
| Loki | http://localhost:3100/ready | used through Grafana → Explore |
| Alloy UI | http://localhost:12345 | shows the log pipeline components |

Grafana's datasources and dashboard are **provisioned from files** in `monitoring/grafana/`,
so nothing has to be clicked by hand.

Stop everything with `docker compose down`. Add `-v` to delete all data (reports,
metrics and logs).

## API

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/items` | create a lost or found report; returns suggested matches |
| `GET` | `/api/items` | list reports; filters `type`, `category`, `location`, `status`, word search `q` |
| `GET` | `/api/items/<id>/matches` | matches of one report, with the other person's contact |
| `PATCH` | `/api/matches/<id>` | `{"action": "confirm"}` or `{"action": "reject"}` |
| `GET` | `/health` | `{"status": "ok", "database": "ok", "version": ...}`; returns 503 if the DB fails |
| `GET` | `/metrics` | Prometheus metrics |

A finder can add a hidden **verification detail** (for example "name sticker on the back").
It is never returned by the API. The finder asks the owner to describe it before handing
the item over.

## Matching

Only reports of the **same category** are compared, and a found item cannot be found
more than one day before it was lost. The score is out of 100:

| Part | Points |
|---|---|
| Same location | 30 (for "Other", the written place must match too) |
| Date gap | `20 × (1 − days/7)`; 0 after a week |
| Similar words in title, description and "Other" detail | `50 × overlap coefficient` |

Matches with **score ≥ 50** are suggested. Example: lost "White AirPods Pro" vs. found
"white airpods case" in the same library, one day apart, scores **77**. This exact case is
a unit test in `tests/test_matching.py`.

## Run the tests locally

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -v                          # 34 tests
flask --app app:create_app run --debug   # optional: dev server without Docker
```

## Generate traffic

The script uses only the Python standard library and works against the running app:

```bash
python scripts/generate_traffic.py --duration 120                    # normal traffic, ~15% errors
python scripts/generate_traffic.py --duration 180 --error-ratio 0.5  # makes the HighErrorRate alert fire
python scripts/generate_traffic.py --duration 120 --burst            # adds a 10 s burst of 20 threads
```

It creates lost/found pairs, searches, and opens, confirms and rejects matches. It also
sends bad requests (400) and unknown IDs (404). It prints a summary every 10 seconds.

**ERROR logs for the demo.** Make the database unreadable for a moment, then restore it:

```bash
docker exec lostfound-app chmod 000 /data/lostfound.db   # /health → 503, /api → 500, ERROR logs
docker exec lostfound-app chmod 644 /data/lostfound.db   # back to normal
```

On Git Bash for Windows, prefix both commands with `MSYS_NO_PATHCONV=1`.

**AppDown alert.** Run `docker compose stop app`, wait about 45 s, check Prometheus → Alerts,
then run `docker compose start app`.

## CI/CD

The workflow is `.github/workflows/ci.yml`. It runs on every push to `main` and on pull requests:

1. **build:** install dependencies and compile all Python files.
2. **test:** `pytest`. The JUnit report is uploaded as an artifact.
3. **package:** build the Docker image and smoke-test `/health` inside it. On a push to
   `main`, log in with the built-in `GITHUB_TOKEN` and push the image to GHCR.

If a test fails, the package job does not run, so a broken image is never published.

Pull the published image:

```bash
docker pull ghcr.io/toohat322-hue/campus-lost-found:latest
```

## Useful Loki queries (Grafana → Explore → Loki)

| Goal | LogQL |
|---|---|
| All app logs | `{service="app"}` |
| Filter by level | `{service="app", level="ERROR"}` (or `WARNING`, `INFO`) |
| Text search | `{service="app"} \|= "Item returned"` |
| Startup line with team names | `{service="app"} \|= "Application started"` |
| Parse JSON fields | `{service="app"} \| json \| endpoint="/api/items"` |

## Metrics

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total` | counter | `method`, `endpoint` (route template), `status` |
| `http_request_duration_seconds` | histogram | `endpoint` |
| `app_info` | gauge (always 1) | `version`, `student_info` |
| `lostfound_items` | gauge, read from SQLite at scrape time | `type`, `status`, `category` |
| `lostfound_matches` | gauge, read from SQLite at scrape time | `status` |

Alert rules (`monitoring/prometheus/alert_rules.yml`):
- **AppDown:** the app cannot be scraped for 30 s.
- **HighErrorRate:** more than 20% of requests return 4xx/5xx for 1 minute.

## Project structure

```
.
├── app/                     Flask application
│   ├── __init__.py          create_app(), error handlers, startup log
│   ├── config.py            categories, locations, threshold, env variables
│   ├── db.py                SQLite schema, demo data, match storage
│   ├── matching.py          pure scoring functions (no Flask, no DB)
│   ├── logging_config.py    JSON log formatter → stdout
│   ├── metrics.py           HTTP metrics + business metrics collector
│   ├── routes.py            API, /health, /metrics, page
│   ├── templates/           index.html, icons.html
│   └── static/              app.js, style.css (no framework)
├── tests/                   pytest: matching + API
├── scripts/generate_traffic.py
├── monitoring/
│   ├── prometheus/          prometheus.yml, alert_rules.yml
│   ├── grafana/             provisioning (datasources, dashboards) + lost-found.json
│   ├── loki/loki-config.yml
│   └── alloy/config.alloy
├── .github/workflows/ci.yml
├── Dockerfile
├── docker-compose.yml
├── .env.example             copy to .env (never commit .env)
└── docs/                    architecture diagram + screenshots
```

## Team

| Member | Student ID | Main responsibility |
|---|---|---|
| Abdelfattah Kouidri | 20222022583 | Application, tests, Docker packaging |
| Mohammed Khaled Altattan | 20242022124 | Web page, CI/CD pipeline, monitoring, logging, traffic script |

## AI assistance statement

We used **Claude Code** (Anthropic) as an AI coding assistant throughout the project.
It helped us write the application code, the tests, the configuration files and this
README. It also helped us debug problems during setup. We used **Google Stitch** to
explore the visual design of the web page.

We chose the features and the tools ourselves. We ran every part of the system, checked
the results and took the screenshots ourselves. Both of us can explain every
configuration file in this repository.

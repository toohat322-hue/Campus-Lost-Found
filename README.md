# Campus Lost & Found

ESOF401 final project: a small Flask app for lost and found reports on campus. It is packaged with Docker, built by GitHub Actions, monitored with Prometheus and Grafana, and its logs go to Loki.

> Work in progress: the full README (quick start, URLs, Loki queries, team, AI statement) comes later.

## Run locally (development)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
flask --app app:create_app run --debug               # http://localhost:5000
pytest -v
```

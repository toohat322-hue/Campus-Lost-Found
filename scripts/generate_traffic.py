"""Generate realistic traffic (and some errors) against the Campus Lost & Found app.

Uses only the Python standard library, so it runs without installing anything:

    python scripts/generate_traffic.py                       # 120 s, ~15% errors
    python scripts/generate_traffic.py --duration 300
    python scripts/generate_traffic.py --error-ratio 0.5     # triggers the HighErrorRate alert
    python scripts/generate_traffic.py --burst               # also 20 parallel threads for 10 s

What it does in a loop: reports lost items and matching found items, searches with filters,
opens matches, confirms or rejects some of them, and (according to --error-ratio) sends
invalid requests: missing title, future date, unknown category (→ 400), unknown item (→ 404).
"""
import argparse
import json
import random
import threading
import time
import urllib.error
import urllib.request
from urllib.parse import urlencode
from collections import Counter
from datetime import date, timedelta

# (title, category, location, description) — realistic campus items.
ITEMS = [
    ("White AirPods Pro", "Electronics", "Library", "white case, small scratch"),
    ("Black wallet", "Wallet & Cards", "Cafeteria", "leather wallet with student card"),
    ("Car keys", "Keys", "Parking Lot", "toyota key with red keychain"),
    ("Blue backpack", "Bags", "A Block", "navy backpack with laptop sleeve"),
    ("Grey hoodie", "Clothing", "Sports Hall", "grey university hoodie size M"),
    ("Calculus notebook", "Books & Notes", "B Block", "green notebook with calculus notes"),
    ("Student ID card", "ID & Documents", "C Block", "engineering faculty student card"),
    ("Silver bracelet", "Jewelry & Accessories", "Dormitory", "thin silver bracelet"),
    ("Phone charger", "Electronics", "Library", "black usb-c charger and cable"),
    ("Umbrella", "Other", "Main Gate", "black folding umbrella"),
]

stats = Counter()               # responses by status code
stats_lock = threading.Lock()


def call(base_url, method, path, body=None):
    """Send one request; returns (status, parsed JSON or None). Never raises on HTTP errors."""
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base_url + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            status, payload = response.status, response.read()
    except urllib.error.HTTPError as error:        # 4xx / 5xx still have a status code
        status, payload = error.code, error.read()
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        status, payload = "no-connection", b""
    with stats_lock:
        stats[status] += 1
    try:
        return status, json.loads(payload) if payload else None
    except ValueError:
        return status, None


def report(base_url, kind, item, days_ago):
    title, category, location, description = item
    body = {"type": kind, "title": title, "category": category, "location": location,
            "description": description, "contact": f"{kind}-{random.randint(1, 999)}@uni.edu",
            "event_date": (date.today() - timedelta(days=days_ago)).isoformat()}
    if category == "Other":
        body["category_detail"] = title.lower()
    if kind == "found":
        body["secret_detail"] = "a small detail only the owner knows"
    return call(base_url, "POST", "/api/items", body)


def normal_step(base_url):
    """One realistic user action."""
    action = random.random()
    item = random.choice(ITEMS)
    if action < 0.35:
        # A lost report and, usually, its found counterpart one day later → a suggested match.
        status, data = report(base_url, "lost", item, days_ago=2)
        if status == 201 and random.random() < 0.8:
            report(base_url, "found", item, days_ago=1)
    elif action < 0.65:
        params = random.choice([{}, {"type": "lost"}, {"type": "found"}, {"category": item[1]},
                                {"q": item[0].split()[-1].lower()}, {"status": "open"}])
        call(base_url, "GET", "/api/items?" + urlencode(params))   # urlencode: spaces, & → %20, %26
    elif action < 0.85:
        status, data = call(base_url, "GET", "/api/items?status=matched")
        if status == 200 and data and data["items"]:
            item_id = random.choice(data["items"])["id"]
            status, matches = call(base_url, "GET", f"/api/items/{item_id}/matches")
            suggested = [m for m in (matches or {}).get("matches", []) if m["status"] == "suggested"]
            if suggested and random.random() < 0.5:
                decision = "confirm" if random.random() < 0.7 else "reject"
                call(base_url, "PATCH", f"/api/matches/{suggested[0]['match_id']}", {"action": decision})
    else:
        call(base_url, "GET", "/")
        call(base_url, "GET", "/health")


def error_step(base_url):
    """One request that is SUPPOSED to fail (shows up as warnings in logs and errors in Grafana)."""
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    good = {"type": "lost", "title": "Test", "category": "Keys", "location": "Library",
            "event_date": date.today().isoformat(), "contact": "x@uni.edu"}
    choice = random.randint(1, 5)
    if choice == 1:
        call(base_url, "POST", "/api/items", dict(good, title=""))                 # 400 missing title
    elif choice == 2:
        call(base_url, "POST", "/api/items", dict(good, event_date=tomorrow))      # 400 future date
    elif choice == 3:
        call(base_url, "POST", "/api/items", dict(good, category="Spaceships"))    # 400 unknown category
    elif choice == 4:
        call(base_url, "GET", f"/api/items/{random.randint(100000, 999999)}/matches")  # 404 unknown item
    else:
        call(base_url, "PATCH", "/api/matches/999999", {"action": "confirm"})     # 404 unknown match


def burst(base_url, seconds=10, threads=20):
    """Many parallel requests → higher response times on the p95 panel."""
    end = time.time() + seconds

    def worker():
        while time.time() < end:
            call(base_url, "GET", "/api/items?" + urlencode({"q": "airpods white case"}))

    workers = [threading.Thread(target=worker) for _ in range(threads)]
    for w in workers:
        w.start()
    for w in workers:
        w.join()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", default="http://localhost:5000", help="app base URL")
    parser.add_argument("--duration", type=int, default=120, help="seconds to run (default 120)")
    parser.add_argument("--error-ratio", type=float, default=0.15, help="share of bad requests, 0-1 (default 0.15)")
    parser.add_argument("--burst", action="store_true", help="add a 10 s burst of 20 parallel threads in the middle")
    args = parser.parse_args()
    base_url = args.url.rstrip("/")

    print(f"Sending traffic to {base_url} for {args.duration}s (error ratio {args.error_ratio:.0%})")
    start = last_print = time.time()
    burst_done = not args.burst
    while time.time() - start < args.duration:
        if random.random() < args.error_ratio:
            error_step(base_url)
        else:
            normal_step(base_url)
        if not burst_done and time.time() - start > args.duration / 2:
            print("Burst: 20 threads for 10 s ...")
            burst(base_url)
            burst_done = True
        if time.time() - last_print >= 10:
            last_print = time.time()
            with stats_lock:
                summary = ", ".join(f"{code}: {n}" for code, n in sorted(stats.items(), key=str))
                total = sum(stats.values())
            print(f"[{int(last_print - start):>4}s] {total} requests - {summary}")
        time.sleep(random.uniform(0.05, 0.25))

    print("Done. Totals by status:", dict(sorted(stats.items(), key=lambda kv: str(kv[0]))))


if __name__ == "__main__":
    main()

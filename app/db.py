"""SQLite access: schema, one connection per request, item/match helpers, demo data."""
import json
import os
import sqlite3
from datetime import date, datetime, timedelta, timezone

from flask import current_app, g

from app.matching import find_matches, score_pair

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    type           TEXT NOT NULL CHECK (type IN ('lost', 'found')),
    title          TEXT NOT NULL,
    category       TEXT NOT NULL,
    category_detail TEXT NOT NULL DEFAULT '',     -- what the item is when category = 'Other'
    location       TEXT NOT NULL,
    location_detail TEXT NOT NULL DEFAULT '',     -- the exact place when location = 'Other'
    description    TEXT NOT NULL DEFAULT '',
    event_date     TEXT NOT NULL,
    contact        TEXT NOT NULL,
    secret_detail  TEXT,
    status         TEXT NOT NULL DEFAULT 'open'
                   CHECK (status IN ('open', 'matched', 'returned')),
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS matches (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lost_id     INTEGER NOT NULL REFERENCES items(id),
    found_id    INTEGER NOT NULL REFERENCES items(id),
    score       INTEGER NOT NULL,
    reasons     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'suggested'
                CHECK (status IN ('suggested', 'confirmed', 'rejected')),
    created_at  TEXT NOT NULL,
    UNIQUE (lost_id, found_id)
);
"""


def connect(path):
    conn = sqlite3.connect(path, timeout=5)   # wait up to 5 s if another thread is writing
    conn.row_factory = sqlite3.Row            # rows behave like dicts: row["title"]
    return conn


def get_db():
    """Connection for the current request (stored on flask.g, closed at teardown)."""
    if "db" not in g:
        g.db = connect(current_app.config["DB_PATH"])
    return g.db


def close_db(_error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def now_utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db(path, seed_demo=False):
    """Create the folder and tables if needed; optionally insert demo data. Returns #seeded."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        seeded = 0
        if seed_demo and conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0:
            for item in demo_items():
                insert_item_with_matches(conn, item)
                seeded += 1
        return seeded
    finally:
        conn.close()


def insert_item_with_matches(conn, item, chosen_lost_id=None):
    """Insert a report, run the matching algorithm and store suggested matches.

    chosen_lost_id: the finder clicked "I found it" on this lost report, so a
    match with it is always suggested (the owner still has to confirm it).
    Returns (new_item_id, [(match_id, other_item_id, score, reasons), ...]).
    """
    with conn:   # one transaction: everything is saved, or nothing
        cursor = conn.execute(
            "INSERT INTO items (type, title, category, category_detail, location, location_detail,"
            " description, event_date, contact, secret_detail, status, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)",
            (item["type"], item["title"], item["category"], item.get("category_detail", ""),
             item["location"], item.get("location_detail", ""), item["description"],
             item["event_date"], item["contact"], item.get("secret_detail"), now_utc()))
        item_id = cursor.lastrowid

        other_type = "found" if item["type"] == "lost" else "lost"
        rows = conn.execute(
            "SELECT * FROM items WHERE type = ? AND category = ? AND status IN ('open', 'matched')",
            (other_type, item["category"])).fetchall()
        new_item = dict(item, id=item_id, status="open")
        matches = find_matches(new_item, [dict(r) for r in rows])

        if chosen_lost_id is not None:
            # Put the report the finder chose first, even if its score is below the threshold.
            matches = [m for m in matches if m[0] != chosen_lost_id]
            chosen = dict(conn.execute("SELECT * FROM items WHERE id = ?", (chosen_lost_id,)).fetchone())
            score, reasons = score_pair(chosen, new_item)
            matches.insert(0, (chosen_lost_id, score, ["The finder selected this lost report"] + reasons))

        suggestions = []
        for other_id, score, reasons in matches:
            lost_id, found_id = (item_id, other_id) if item["type"] == "lost" else (other_id, item_id)
            cursor = conn.execute(
                "INSERT INTO matches (lost_id, found_id, score, reasons, status, created_at)"
                " VALUES (?, ?, ?, ?, 'suggested', ?)",
                (lost_id, found_id, score, json.dumps(reasons), now_utc()))
            conn.execute("UPDATE items SET status = 'matched' WHERE id IN (?, ?)", (lost_id, found_id))
            suggestions.append((cursor.lastrowid, other_id, score, reasons))
    return item_id, suggestions


def reopen_if_no_suggestions(conn, item_ids):
    """Items that were 'matched' but have no suggested match left go back to 'open'."""
    for item_id in item_ids:
        conn.execute(
            "UPDATE items SET status = 'open' WHERE id = ? AND status = 'matched'"
            " AND NOT EXISTS (SELECT 1 FROM matches WHERE status = 'suggested'"
            " AND (lost_id = ? OR found_id = ?))",
            (item_id, item_id, item_id))


def demo_items():
    """~6 realistic reports (dates relative to today) including one matching AirPods pair."""
    def days_ago(n):
        return (date.today() - timedelta(days=n)).isoformat()

    return [
        {"type": "lost", "title": "White AirPods Pro", "category": "Electronics",
         "location": "Library", "description": "white case, left earbud scratched",
         "event_date": days_ago(2), "contact": "student1@uni.edu"},
        {"type": "lost", "title": "Blue backpack", "category": "Bags",
         "location": "Cafeteria", "description": "navy blue backpack with laptop sleeve",
         "event_date": days_ago(5), "contact": "student2@uni.edu"},
        {"type": "found", "title": "Car keys", "category": "Keys",
         "location": "Parking Lot", "description": "toyota key with red keychain",
         "event_date": days_ago(3), "contact": "security@uni.edu",
         "secret_detail": "keychain has a small bear"},
        {"type": "lost", "title": "Student ID card", "category": "ID & Documents",
         "location": "B Block", "description": "engineering faculty student card",
         "event_date": days_ago(1), "contact": "student3@uni.edu"},
        {"type": "found", "title": "Black umbrella", "category": "Other", "category_detail": "umbrella",
         "location": "Main Gate", "description": "folding umbrella",
         "event_date": days_ago(4), "contact": "student4@uni.edu",
         "secret_detail": "broken spoke on one side"},
        {"type": "lost", "title": "Thermos", "category": "Other", "category_detail": "metal water bottle",
         "location": "Other", "location_detail": "Corridor near A Block",
         "description": "grey thermos with a university sticker",
         "event_date": days_ago(2), "contact": "student6@uni.edu"},
        {"type": "found", "title": "AirPods", "category": "Electronics",
         "location": "Library", "description": "white airpods case near the printers",
         "event_date": days_ago(1), "contact": "student5@uni.edu",
         "secret_detail": "scratch on the case lid"},
    ]

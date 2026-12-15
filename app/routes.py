"""HTTP routes: 4 API endpoints + /health + /metrics + the HTML page."""
import json
import logging
from datetime import date

from flask import Blueprint, Response, jsonify, render_template, request
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app import config
from app.db import get_db, insert_item_with_matches, now_utc, reopen_if_no_suggestions
from app.logging_config import LOGGER_NAME
from app.matching import tokenize

log = logging.getLogger(LOGGER_NAME)
bp = Blueprint("main", __name__)

PUBLIC_FIELDS = ["id", "type", "title", "category", "category_detail", "location",
                 "location_detail", "description", "event_date", "status", "created_at"]
DETAIL_MAX = 50   # max length of the text typed when "Other" is chosen


def public_item(row, include_contact=False):
    """Fields that are safe to return. secret_detail is NEVER returned."""
    item = {field: row[field] for field in PUBLIC_FIELDS}
    if include_contact:
        item["contact"] = row["contact"]
    return item


def error(status, message):
    return jsonify({"error": message}), status


def not_found(what, resource_id):
    log.warning("Resource not found", extra={"fields": {"resource": what, "id": resource_id}})
    return error(404, f"{what} not found")


def validate_report(body):
    """Return (clean_item, None) if valid, otherwise (None, reason)."""
    if not isinstance(body, dict):
        return None, "request body must be a JSON object"
    item = {key: str(body.get(key) or "").strip()
            for key in ("type", "title", "category", "category_detail", "location",
                        "location_detail", "description", "event_date", "contact", "secret_detail")}
    if item["type"] not in ("lost", "found"):
        return None, "type must be 'lost' or 'found'"
    if not item["title"]:
        return None, "title is required"
    if len(item["title"]) > 100:
        return None, "title must be at most 100 characters"
    if item["category"] not in config.CATEGORIES:
        return None, "unknown category"
    if item["location"] not in config.LOCATIONS:
        return None, "unknown location"
    # "Other" needs a few words: what the item is / where exactly it was.
    for field, question in (("category", "what the item is"), ("location", "where exactly")):
        detail = field + "_detail"
        if item[field] != "Other":
            item[detail] = ""                   # only kept for "Other"
        elif not item[detail]:
            return None, f"please write {question} when {field} is 'Other'"
        elif len(item[detail]) > DETAIL_MAX:
            return None, f"{detail} must be at most {DETAIL_MAX} characters"
    try:
        event_date = date.fromisoformat(item["event_date"])
    except ValueError:
        return None, "event_date must be a date like 2026-12-01"
    if event_date > date.today():
        return None, "date cannot be in the future"
    item["event_date"] = event_date.isoformat()
    if not item["contact"]:
        return None, "contact is required"
    if item["type"] == "lost" or not item["secret_detail"]:
        item["secret_detail"] = None          # hidden detail only makes sense for found items

    # Optional: the finder clicked "I found it" on a lost report.
    item["lost_item_id"] = None
    if body.get("lost_item_id") is not None:
        if item["type"] != "found":
            return None, "lost_item_id can only be sent with type 'found'"
        try:
            item["lost_item_id"] = int(body["lost_item_id"])
        except (TypeError, ValueError):
            return None, "lost_item_id must be a number"
    return item, None


# --- Page ----------------------------------------------------------------------
@bp.get("/")
def index():
    return render_template("index.html", student_info=config.STUDENT_INFO,
                           categories=config.CATEGORIES, locations=config.LOCATIONS)


# --- API -----------------------------------------------------------------------
@bp.post("/api/items")
def create_item():
    item, reason = validate_report(request.get_json(silent=True))
    if reason:
        log.warning("Invalid report rejected", extra={"fields": {"reason": reason}})
        return error(400, reason)

    conn = get_db()
    lost_id = item.pop("lost_item_id")
    if lost_id is not None:
        lost = conn.execute("SELECT * FROM items WHERE id = ?", (lost_id,)).fetchone()
        if lost is None or lost["type"] != "lost" or lost["status"] == "returned":
            reason = "this lost report does not exist or was already returned"
            log.warning("Invalid report rejected", extra={"fields": {"reason": reason, "lost_item_id": lost_id}})
            return error(400, reason)

    item_id, suggestions = insert_item_with_matches(conn, item, chosen_lost_id=lost_id)
    log.info("Item reported", extra={"fields": {
        "item_id": item_id, "type": item["type"], "category": item["category"],
        "location": item["location"], "chosen_lost_id": lost_id}})

    suggested = []
    for match_id, other_id, score, reasons in suggestions:
        lost_id, found_id = (item_id, other_id) if item["type"] == "lost" else (other_id, item_id)
        log.info("Possible match suggested", extra={"fields": {
            "match_id": match_id, "lost_id": lost_id, "found_id": found_id, "score": score}})
        other = conn.execute("SELECT * FROM items WHERE id = ?", (other_id,)).fetchone()
        suggested.append({"match_id": match_id, "score": score, "reasons": reasons,
                          "item": public_item(other)})

    row = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return jsonify({"item": public_item(row), "suggested_matches": suggested}), 201


@bp.get("/api/items")
def list_items():
    sql = "SELECT * FROM items WHERE 1 = 1"
    params = []
    for field in ("type", "category", "location", "status"):     # exact-match filters
        value = request.args.get(field)
        if value:
            sql += f" AND {field} = ?"                            # field comes from our list, not the user
            params.append(value)
    # Free-text search by WORDS: "white airpods" also finds "White AirPods Pro".
    # Reports containing more of the words come first, then the newest.
    words = sorted(tokenize(request.args.get("q", "")))[:5]
    order = "id DESC"
    if words:
        text = "(title || ' ' || description || ' ' || category_detail || ' ' || location_detail)"
        hits = " + ".join(f"({text} LIKE ?)" for _ in words)   # each LIKE is 1 or 0
        likes = [f"%{w}%" for w in words]
        sql += f" AND ({hits}) > 0"
        params += likes
        order = f"({hits}) DESC, id DESC"
        params += likes
    sql += f" ORDER BY {order} LIMIT 50"
    rows = get_db().execute(sql, params).fetchall()
    return jsonify({"items": [public_item(r) for r in rows]})


@bp.get("/api/items/<int:item_id>/matches")
def item_matches(item_id):
    conn = get_db()
    item = conn.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if item is None:
        return not_found("item", item_id)

    rows = conn.execute(
        "SELECT * FROM matches WHERE (lost_id = ? OR found_id = ?)"
        " AND status IN ('suggested', 'confirmed') ORDER BY score DESC",
        (item_id, item_id)).fetchall()
    result = []
    for match in rows:
        other_id = match["found_id"] if match["lost_id"] == item_id else match["lost_id"]
        other = conn.execute("SELECT * FROM items WHERE id = ?", (other_id,)).fetchone()
        entry = {"match_id": match["id"], "score": match["score"],
                 "reasons": json.loads(match["reasons"]), "status": match["status"],
                 "other_item": public_item(other, include_contact=True)}
        if other["type"] == "found":
            entry["verification"] = "Ask the finder to confirm the hidden detail"
        result.append(entry)
    return jsonify({"item": public_item(item), "matches": result})


@bp.patch("/api/matches/<int:match_id>")
def update_match(match_id):
    body = request.get_json(silent=True) or {}
    action = body.get("action") if isinstance(body, dict) else None
    if action not in ("confirm", "reject"):
        log.warning("Invalid match action rejected", extra={"fields": {"match_id": match_id}})
        return error(400, "action must be 'confirm' or 'reject'")

    conn = get_db()
    match = conn.execute("SELECT * FROM matches WHERE id = ?", (match_id,)).fetchone()
    if match is None:
        return not_found("match", match_id)
    lost_id, found_id = match["lost_id"], match["found_id"]

    with conn:   # one transaction
        new_status = "confirmed" if action == "confirm" else "rejected"
        # "AND status = 'suggested'" makes the change safe if two people click at once.
        changed = conn.execute("UPDATE matches SET status = ? WHERE id = ? AND status = 'suggested'",
                               (new_status, match_id)).rowcount
        if changed == 0:
            return error(409, f"match is already {match['status']}")

        if action == "confirm":
            conn.execute("UPDATE items SET status = 'returned' WHERE id IN (?, ?)", (lost_id, found_id))
            # The other suggestions of these two items can no longer be right.
            others = conn.execute(
                "SELECT lost_id, found_id FROM matches WHERE status = 'suggested'"
                " AND (lost_id IN (?, ?) OR found_id IN (?, ?))",
                (lost_id, found_id, lost_id, found_id)).fetchall()
            conn.execute(
                "UPDATE matches SET status = 'rejected' WHERE status = 'suggested'"
                " AND (lost_id IN (?, ?) OR found_id IN (?, ?))",
                (lost_id, found_id, lost_id, found_id))
            reopen_if_no_suggestions(conn, {i for row in others for i in row})
        else:
            reopen_if_no_suggestions(conn, (lost_id, found_id))

    if action == "confirm":
        log.info("Item returned to owner", extra={"fields": {
            "match_id": match_id, "lost_id": lost_id, "found_id": found_id}})
    else:
        log.info("Match rejected", extra={"fields": {"match_id": match_id}})
    return jsonify({"match_id": match_id, "status": new_status})


# --- Operations ----------------------------------------------------------------
@bp.get("/health")
def health():
    try:
        get_db().execute("SELECT 1").fetchone()
    except Exception:
        log.error("Health check failed", exc_info=True)
        return jsonify({"status": "error", "database": "unavailable"}), 503
    return jsonify({"status": "ok", "database": "ok", "version": config.VERSION})


@bp.get("/metrics")
def metrics():
    return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

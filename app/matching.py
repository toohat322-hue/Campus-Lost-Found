"""Matching algorithm: suggests which lost and found reports may be the same item.

Only PURE functions here (dicts in, values out): no Flask, no database.
That keeps them easy to unit-test and easy to explain. The scoring rules
are explained in the README (section "Matching").
"""
import re
from datetime import date

from app.config import MATCH_THRESHOLD

STOP_WORDS = {"a", "an", "the", "and", "or", "with", "of", "in", "on", "my", "is",
              "it", "at", "to", "for", "ve", "bir", "ile"}
WORD_PATTERN = re.compile(r"[a-z0-9çğıöşü]+")


def tokenize(text):
    """Return the set of meaningful lowercase words in a text."""
    words = WORD_PATTERN.findall(text.lower())
    return {w for w in words if len(w) >= 2 and w not in STOP_WORDS}


def text_overlap(words_a, words_b):
    """Overlap coefficient: share of the shorter text's words found in the other one."""
    if not words_a or not words_b:
        return 0.0
    return len(words_a & words_b) / min(len(words_a), len(words_b))


def location_label(item):
    """'Library', or for 'Other' the place the user typed: 'Other (corridor)'."""
    detail = item.get("location_detail", "")
    return f"{item['location']} ({detail})" if detail else item["location"]


def same_location(lost, found):
    if lost["location"] != found["location"]:
        return False
    if lost["location"] != "Other":
        return True
    # Two different places can both be "Other", so they only count as the same
    # location when both users typed the same place (e.g. "corridor").
    lost_place = lost.get("location_detail", "").strip().lower()
    found_place = found.get("location_detail", "").strip().lower()
    return lost_place != "" and lost_place == found_place


def item_words(item):
    """Words used for text similarity: title + description + what 'Other' category means."""
    return tokenize(" ".join([item["title"], item["description"], item.get("category_detail", "")]))


def score_pair(lost, found):
    """Compare one lost and one found report. Returns (score 0-100, list of reasons)."""
    if lost["category"] != found["category"]:
        return 0, []

    # Days between the loss and the find (negative = found before the loss date).
    days = (date.fromisoformat(found["event_date"]) - date.fromisoformat(lost["event_date"])).days
    if days < -1:                       # found clearly before it was lost → impossible
        return 0, []

    score = 0
    reasons = []

    if same_location(lost, found):
        score += 30
        reasons.append(f"Same location: {location_label(lost)}")

    gap = abs(days)
    if gap <= 7:
        date_points = round(20 * (1 - gap / 7))
        if date_points > 0:
            score += date_points
            if days == 0:
                reasons.append("Found on the same day it was lost")
            elif days > 0:
                reasons.append(f"Found {days} day{'s' if days > 1 else ''} after it was lost")
            else:
                reasons.append("Found 1 day before the reported loss date")

    lost_words = item_words(lost)
    found_words = item_words(found)
    overlap = text_overlap(lost_words, found_words)
    if overlap > 0:
        score += round(50 * overlap)
        reasons.append("Similar words: " + ", ".join(sorted(lost_words & found_words)))

    return min(score, 100), reasons


def find_matches(new_item, candidates, threshold=MATCH_THRESHOLD):
    """Compare a new report with existing ones.

    Only candidates of the OPPOSITE type, SAME category and still active
    (open or matched) are compared. Returns [(candidate_id, score, reasons)]
    with score >= threshold, best match first.
    """
    results = []
    for candidate in candidates:
        if candidate["type"] == new_item["type"]:
            continue
        if candidate["category"] != new_item["category"]:
            continue
        if candidate["status"] not in ("open", "matched"):
            continue
        if new_item["type"] == "lost":
            score, reasons = score_pair(new_item, candidate)
        else:
            score, reasons = score_pair(candidate, new_item)
        if score >= threshold:
            results.append((candidate["id"], score, reasons))
    results.sort(key=lambda result: result[1], reverse=True)
    return results

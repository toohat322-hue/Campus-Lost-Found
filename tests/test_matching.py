"""Unit tests for the matching algorithm (pure functions, no Flask, no database)."""
from app.matching import find_matches, score_pair, tokenize


def make_item(**overrides):
    item = {"id": 1, "type": "lost", "title": "", "category": "Electronics",
            "location": "Library", "description": "", "event_date": "2026-12-01",
            "status": "open"}
    item.update(overrides)
    return item


# Worked example: lost AirPods vs. found earbuds (expected score 77).
AIRPODS_LOST = make_item(id=1, type="lost", title="White AirPods Pro",
                         description="white case, left earbud scratched",
                         event_date="2026-12-01")
AIRPODS_FOUND = make_item(id=2, type="found", title="AirPods",
                          description="white airpods case near the printers",
                          event_date="2026-12-02")


def test_airpods_worked_example():
    score, reasons = score_pair(AIRPODS_LOST, AIRPODS_FOUND)
    # 30 (same location) + 17 (1 day gap) + 30 (overlap 3/5 = 0.6) = 77
    assert score == 77
    assert score >= 50
    assert "Same location: Library" in reasons
    assert "Found 1 day after it was lost" in reasons
    assert "Similar words: airpods, case, white" in reasons


def test_different_category_scores_zero():
    found = dict(AIRPODS_FOUND, category="Keys")
    assert score_pair(AIRPODS_LOST, found) == (0, [])


def test_found_long_before_lost_scores_zero():
    found = dict(AIRPODS_FOUND, event_date="2026-11-25")  # 6 days before the loss
    assert score_pair(AIRPODS_LOST, found) == (0, [])


def test_found_one_day_before_lost_is_still_allowed():
    # People are often unsure of the exact day, so a 1-day tolerance is allowed.
    found = dict(AIRPODS_FOUND, event_date="2026-11-30")
    score, _ = score_pair(AIRPODS_LOST, found)
    assert score > 0


def test_unrelated_text_different_location_below_threshold():
    lost = make_item(type="lost", title="Black phone charger", location="Library")
    found = make_item(type="found", title="Graphing calculator", location="Cafeteria")
    score, _ = score_pair(lost, found)
    assert score < 50


def test_tokenize_drops_stop_words_and_short_tokens():
    assert tokenize("The keys of my car, with a red tag & X") == {"keys", "car", "red", "tag"}


def test_tokenize_keeps_turkish_letters():
    assert tokenize("Öğrenci kartı ve cüzdan") == {"öğrenci", "kartı", "cüzdan"}


def test_find_matches_filters_and_sorts():
    new_lost = AIRPODS_LOST
    candidates = [
        AIRPODS_FOUND,                                              # good match
        dict(AIRPODS_FOUND, id=3, event_date="2026-12-06"),        # weaker: 30+6+30 = 66
        dict(AIRPODS_FOUND, id=4, location="Cafeteria"),           # 0+17+30 = 47 → below 50
        dict(AIRPODS_FOUND, id=5, type="lost"),                    # same type → ignored
        dict(AIRPODS_FOUND, id=6, status="returned"),              # closed → ignored
        dict(AIRPODS_FOUND, id=7, category="Keys"),                # other category → ignored
    ]
    result = find_matches(new_lost, candidates)
    assert [(candidate_id, score) for candidate_id, score, _ in result] == [(2, 77), (3, 66)]


def test_find_matches_works_when_new_item_is_found():
    result = find_matches(AIRPODS_FOUND, [AIRPODS_LOST])
    assert result == [(1, 77, score_pair(AIRPODS_LOST, AIRPODS_FOUND)[1])]


def test_other_location_counts_only_when_the_typed_place_is_the_same():
    lost = make_item(type="lost", title="Spoon", location="Other", location_detail="Corridor")
    same = make_item(type="found", title="Spoon", location="Other", location_detail="corridor ")
    different = make_item(type="found", title="Spoon", location="Other", location_detail="Garden")
    assert "Same location: Other (Corridor)" in score_pair(lost, same)[1]
    assert not any(r.startswith("Same location") for r in score_pair(lost, different)[1])


def test_category_detail_is_used_for_text_similarity():
    lost = make_item(type="lost", title="Lost item", category="Other", category_detail="silver spoon")
    found = make_item(type="found", title="Found item", category="Other", category_detail="spoon")
    assert "Similar words: item, spoon" in score_pair(lost, found)[1]

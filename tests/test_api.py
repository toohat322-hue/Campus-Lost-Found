"""API tests using Flask's test client and a temporary SQLite database."""
from datetime import date, timedelta

from markupsafe import escape

from app import config

TODAY = date.today()


def report(**overrides):
    body = {"type": "lost", "title": "White AirPods Pro", "category": "Electronics",
            "location": "Library", "description": "white case, left earbud scratched",
            "event_date": (TODAY - timedelta(days=1)).isoformat(), "contact": "owner@uni.edu"}
    body.update(overrides)
    return body


FOUND_AIRPODS = dict(type="found", title="AirPods", description="white airpods case near the printers",
                     event_date=TODAY.isoformat(), contact="finder@uni.edu",
                     secret_detail="scratch on the case lid")


def create_pair(client):
    lost = client.post("/api/items", json=report()).get_json()["item"]
    found = client.post("/api/items", json=report(**FOUND_AIRPODS)).get_json()
    return lost, found


def test_health_ok(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["database"] == "ok"


def test_health_reports_database_failure(app, tmp_path):
    # Point the app at a folder instead of a file → SQLite cannot open it.
    app.config["DB_PATH"] = str(tmp_path)
    response = app.test_client().get("/health")
    assert response.status_code == 503
    assert response.get_json() == {"status": "error", "database": "unavailable"}


def test_create_valid_item(client):
    response = client.post("/api/items", json=report())
    assert response.status_code == 201
    item = response.get_json()["item"]
    assert item["title"] == "White AirPods Pro"
    assert item["status"] == "open"
    assert "contact" not in item and "secret_detail" not in item


def test_missing_title_is_rejected(client):
    response = client.post("/api/items", json=report(title=""))
    assert response.status_code == 400
    assert "title" in response.get_json()["error"]


def test_future_date_is_rejected(client):
    tomorrow = (TODAY + timedelta(days=1)).isoformat()
    response = client.post("/api/items", json=report(event_date=tomorrow))
    assert response.status_code == 400
    assert response.get_json()["error"] == "date cannot be in the future"


def test_unknown_category_is_rejected(client):
    response = client.post("/api/items", json=report(category="Spaceships"))
    assert response.status_code == 400


def test_non_json_body_is_rejected(client):
    response = client.post("/api/items", data="hello", content_type="text/plain")
    assert response.status_code == 400


def test_matching_pair_suggests_a_match(client):
    lost, found = create_pair(client)
    suggestions = found["suggested_matches"]
    assert len(suggestions) == 1
    assert suggestions[0]["item"]["id"] == lost["id"]
    assert suggestions[0]["score"] >= 50
    assert found["item"]["status"] == "matched"


def test_matches_endpoint_shows_other_contact_but_never_secret(client):
    lost, _ = create_pair(client)
    data = client.get(f"/api/items/{lost['id']}/matches").get_json()
    match = data["matches"][0]
    assert match["other_item"]["contact"] == "finder@uni.edu"
    assert "secret_detail" not in match["other_item"]
    assert "verification" in match


def test_confirm_match_marks_both_items_returned(client):
    lost, found = create_pair(client)
    match_id = found["suggested_matches"][0]["match_id"]
    response = client.patch(f"/api/matches/{match_id}", json={"action": "confirm"})
    assert response.status_code == 200
    statuses = {i["id"]: i["status"] for i in client.get("/api/items").get_json()["items"]}
    assert statuses[lost["id"]] == "returned"
    assert statuses[found["item"]["id"]] == "returned"
    # Confirming twice is a conflict.
    assert client.patch(f"/api/matches/{match_id}", json={"action": "confirm"}).status_code == 409


def test_reject_match_reopens_items(client):
    lost, found = create_pair(client)
    match_id = found["suggested_matches"][0]["match_id"]
    assert client.patch(f"/api/matches/{match_id}", json={"action": "reject"}).status_code == 200
    statuses = {i["id"]: i["status"] for i in client.get("/api/items").get_json()["items"]}
    assert statuses[lost["id"]] == "open"
    assert statuses[found["item"]["id"]] == "open"


def test_bad_match_action_and_unknown_match(client):
    assert client.patch("/api/matches/1", json={"action": "delete"}).status_code == 400
    assert client.patch("/api/matches/999", json={"action": "confirm"}).status_code == 404


def test_list_never_contains_secret_detail_or_contact(client):
    create_pair(client)
    items = client.get("/api/items").get_json()["items"]
    assert len(items) == 2
    for item in items:
        assert "secret_detail" not in item
        assert "contact" not in item


def test_list_filters_and_search(client):
    create_pair(client)
    client.post("/api/items", json=report(title="Car keys", category="Keys", description=""))
    assert len(client.get("/api/items?type=found").get_json()["items"]) == 1
    assert len(client.get("/api/items?category=Keys").get_json()["items"]) == 1
    assert len(client.get("/api/items?q=printers").get_json()["items"]) == 1


def test_matches_of_unknown_item_is_404(client):
    response = client.get("/api/items/999/matches")
    assert response.status_code == 404
    assert "error" in response.get_json()


def test_unknown_api_url_returns_json_404(client):
    response = client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.is_json


def test_metrics_endpoint(client):
    create_pair(client)
    text = client.get("/metrics").get_data(as_text=True)
    assert "http_requests_total" in text
    assert "lostfound_items" in text
    assert 'endpoint="/api/items"' in text


def test_index_page_shows_student_info(client):
    response = client.get("/")
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Campus Lost &amp; Found" in page
    assert str(escape(config.STUDENT_INFO)) in page    # names/IDs in the footer (HTML-escaped: & → &amp;)
    assert "<option>Electronics</option>" in page       # dropdowns filled from config


def test_other_category_and_location_need_a_detail(client):
    response = client.post("/api/items", json=report(category="Other"))
    assert response.status_code == 400
    assert "what the item is" in response.get_json()["error"]
    response = client.post("/api/items", json=report(location="Other"))
    assert response.status_code == 400
    assert "where exactly" in response.get_json()["error"]

    response = client.post("/api/items", json=report(category="Other", category_detail="Spoon",
                                                     location="Other", location_detail="Corridor"))
    assert response.status_code == 201
    item = response.get_json()["item"]
    assert item["category_detail"] == "Spoon" and item["location_detail"] == "Corridor"


def test_detail_is_dropped_when_not_other(client):
    item = client.post("/api/items", json=report(location_detail="ignored")).get_json()["item"]
    assert item["location_detail"] == ""


def test_i_found_it_creates_a_match_with_the_chosen_lost_report(client):
    # Different words and place → normal matching would NOT suggest this pair.
    lost = client.post("/api/items", json=report(title="Spoon", category="Other", category_detail="spoon",
                                                 location="Cafeteria", description="")).get_json()["item"]
    body = report(type="found", title="Spoon", category="Other", category_detail="spoon",
                  location="Other", location_detail="Corridor", description="",
                  contact="finder@uni.edu", lost_item_id=lost["id"])
    response = client.post("/api/items", json=body)
    assert response.status_code == 201
    suggestion = response.get_json()["suggested_matches"][0]
    assert suggestion["item"]["id"] == lost["id"]
    assert suggestion["reasons"][0] == "The finder selected this lost report"
    # The owner now sees the finder's contact.
    match = client.get(f"/api/items/{lost['id']}/matches").get_json()["matches"][0]
    assert match["other_item"]["contact"] == "finder@uni.edu"


def test_i_found_it_rejects_bad_lost_reports(client):
    found = client.post("/api/items", json=report(**FOUND_AIRPODS)).get_json()["item"]
    for bad_id in (999, found["id"]):            # unknown id / not a lost report
        response = client.post("/api/items", json=report(**dict(FOUND_AIRPODS, lost_item_id=bad_id)))
        assert response.status_code == 400
    response = client.post("/api/items", json=report(lost_item_id=found["id"]))   # type lost
    assert response.status_code == 400


def test_search_matches_words_in_any_order(client):
    create_pair(client)
    titles = [i["title"] for i in client.get("/api/items?q=airpods white").get_json()["items"]]
    assert set(titles) == {"White AirPods Pro", "AirPods"}
    titles = [i["title"] for i in client.get("/api/items?q=pro earbud&type=lost").get_json()["items"]]
    assert titles == ["White AirPods Pro"]

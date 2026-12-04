"""Scheduled scans: the library's interval, a series' own interval, and the routes that set them."""
import os
from datetime import timedelta

from conftest import PASSWORD, add_volume, login
from mymangalib.database import db
from mymangalib.models import Manga
from mymangalib.server import scan_schedule

def manga_id(client, auth, title):
    items = client.get("/api/v1/manga?list=all", headers=auth).get_json()["items"]
    return next(item["id"] for item in items if item["title"] == title)

def chapters(client, auth, manga):
    return client.get(f"/api/v1/manga/{manga}", headers=auth).get_json()["total_chapters"]

def add_library(app, client, auth):
    library = app.config["TEST_LIBRARY"]
    client.post("/api/v1/library/paths", headers=auth, json={"path": library})
    return library

def test_library_interval_is_validated_and_saved(client, auth):
    assert client.put("/api/v1/server/config", headers=auth, json={"scan_interval": 60}).get_json()["scan_interval"] == 60
    for bad in (2, -5, "60", True, 60 * 24 * 8):
        assert client.put("/api/v1/server/config", headers=auth, json={"scan_interval": bad}).status_code == 400
    schedule = client.get("/api/v1/library", headers=auth).get_json()["scan_schedule"]
    assert schedule["interval"] == 60 and schedule["last_scan"] is None and schedule["running"] is False

def test_nothing_is_due_while_off(app):
    with app.app_context():
        assert scan_schedule.run_due() is None

def test_library_scan_runs_when_due(app, client, auth):
    library = add_library(app, client, auth)
    client.put("/api/v1/server/config", headers=auth, json={"scan_interval": 60})
    add_volume(library, "Alpha", "Alpha v03 (2021).cbz")
    alpha = manga_id(client, auth, "Alpha")

    with app.app_context():
        job = scan_schedule.run_due()
        assert job["status"] == "done", job
        assert job["message"] == "Scanned the library: 0 new, 1 with new chapters"
        # Just scanned, so not due again until the interval has passed
        assert scan_schedule.run_due() is None
        assert scan_schedule.library_due(scan_schedule.now() + timedelta(minutes=61))
    assert chapters(client, auth, alpha) == 3
    schedule = client.get("/api/v1/library", headers=auth).get_json()["scan_schedule"]
    assert schedule["last_scan"] is not None and schedule["next_scan"] > schedule["last_scan"]

def test_owner_scan_counts_as_the_library_scan(app, client, auth):
    add_library(app, client, auth)
    client.put("/api/v1/server/config", headers=auth, json={"scan_interval": 60})
    client.post("/api/v1/library/scan", headers=auth, json={})
    with app.app_context():
        assert scan_schedule.run_due() is None

def test_series_schedule(app, client, auth):
    library = add_library(app, client, auth)
    alpha = manga_id(client, auth, "Alpha")
    url = f"/api/v1/manga/{alpha}/scan-schedule"
    assert client.put(url, headers=auth, json={"interval": 3}).status_code == 400
    assert client.put(url, headers=auth, json={}).status_code == 400
    assert client.put(url, headers=auth, json={"interval": 30}).get_json()["scan_schedule"]["interval"] == 30
    assert client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["scan_schedule"]["interval"] == 30

    add_volume(library, "Alpha", "Alpha v03 (2021).cbz")
    os.makedirs(os.path.join(library, "Gamma"))
    add_volume(library, "Gamma", "Gamma v01.cbz")
    with app.app_context():
        # The library schedule is off: only Alpha is checked, so Gamma isn't found yet
        job = scan_schedule.run_due()
        assert job["message"] == "Checked 1 series: 1 with new chapters", job
        assert scan_schedule.run_due() is None
        later = scan_schedule.now() + timedelta(minutes=31)
        assert scan_schedule.due_series(later) == [alpha]
    assert chapters(client, auth, alpha) == 3
    assert "Gamma" not in [item["title"] for item in client.get("/api/v1/manga?list=all", headers=auth).get_json()["items"]]

    # null goes back to the library's schedule only
    assert client.put(url, headers=auth, json={"interval": None}).get_json()["scan_schedule"]["interval"] is None
    with app.app_context():
        assert db.session.get(Manga, alpha).scan_interval is None

def test_a_library_scan_resets_series_checks(app, client, auth):
    add_library(app, client, auth)
    alpha = manga_id(client, auth, "Alpha")
    client.put(f"/api/v1/manga/{alpha}/scan-schedule", headers=auth, json={"interval": 30})
    client.post("/api/v1/library/scan", headers=auth, json={})
    with app.app_context():
        assert scan_schedule.due_series(scan_schedule.now()) == []

def test_schedule_routes_are_owner_only(client, auth):
    # Accounts the owner creates are approved
    client.post("/api/v1/auth/register", headers=auth, json={"username": "reader", "password": PASSWORD})
    reader = {"Authorization": f"Bearer {login(client, 'reader').get_json()['token']}"}
    alpha = manga_id(client, auth, "Alpha")
    assert client.put(f"/api/v1/manga/{alpha}/scan-schedule", headers=reader, json={"interval": 30}).status_code == 403
    assert client.get(f"/api/v1/manga/{alpha}", headers=reader).get_json()["scan_schedule"] is None

import base64, os, time, zipfile

import pymupdf
import pytest
from sqlalchemy import text

from conftest import PNG, PASSWORD, register, login, add_volume, scan
from mymangalib.database import db, add_missing_columns, fill_missing_release_years
from mymangalib.models import Manga

def manga_id_by_title(client, auth, title):
    items = client.get("/api/v1/manga?list=all", headers=auth).get_json()["items"]
    return next(item["id"] for item in items if item["title"] == title)

# --- Auth ---

def test_server_info_is_public_and_reports_setup(client):
    info = client.get("/api/v1/server/info").get_json()
    assert info["api_version"] == 10
    assert info["needs_setup"] is True
    assert info["registration_open"] is True

def test_first_user_is_owner_then_registration_closes(client):
    response = register(client, "owner")
    assert response.status_code == 201
    assert response.get_json()["user"]["is_owner"] is True

    response = register(client, "someone")
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "registration_closed"

def test_login_returns_token_for_me(client):
    register(client, "owner")
    assert login(client, "owner", "wrong").status_code == 401
    assert login(client, "nobody").status_code == 401

    token = login(client, "owner").get_json()["token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.get_json()["user"]["username"] == "owner"

def test_spaces_around_the_username_are_ignored(app, client):
    assert register(client, "  owner \t").get_json()["user"]["username"] == "owner"
    assert login(client, " owner  ").status_code == 200
    # The classic login form too
    response = client.post("/login", data={"username": " owner ", "password": PASSWORD})
    assert response.status_code == 302 and "/login" not in response.headers["Location"]

def test_account_saved_with_spaces_can_still_log_in(app, client):
    """Older versions didn't trim names, so an account may be stored with spaces."""
    register(client, "owner")
    with app.app_context():
        db.session.execute(text("UPDATE user SET username = ' spaced '"))
        db.session.commit()
    response = login(client, " spaced ")
    assert response.status_code == 200
    # The login spots the invalid name and makes them pick a new one
    assert response.get_json()["user"]["must_change_username"] is True
    headers = {"Authorization": f"Bearer {response.get_json()['token']}"}
    assert client.get("/api/v1/manga", headers=headers).status_code == 403
    response = client.put("/api/v1/auth/username", headers=headers, json={"username": "spaced"})
    assert response.get_json()["user"] == {**response.get_json()["user"], "username": "spaced", "must_change_username": False}
    assert client.get("/api/v1/manga", headers=headers).status_code == 200

def test_unapproved_user_cannot_log_in(app, client, auth):
    # The owner (an admin) can add users. Those are approved, so make one that isn't.
    app.config["ALLOW_NEW_USERS"] = True
    anonymous = app.test_client()
    assert register(anonymous, "pending").status_code == 201
    response = login(anonymous, "pending")
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "not_approved"

def test_missing_or_bad_token_is_json_401_not_redirect(client, auth):
    for headers in ({}, {"Authorization": "Bearer not-a-token"}):
        response = client.get("/api/v1/manga", headers=headers)
        assert response.status_code == 401
        assert response.get_json()["error"]["code"] == "unauthorized"

def test_session_cookie_does_not_authenticate_api_v1(client):
    register(client, "owner")
    client.post("/login", data={"username": "owner", "password": PASSWORD})
    assert client.get("/api/v1/auth/me").status_code == 401

def test_unknown_route_is_json_404(client, auth):
    response = client.get("/api/v1/nope", headers=auth)
    assert response.status_code == 404
    assert "error" in response.get_json()

def test_logout_revokes_token(client, auth):
    assert client.post("/api/v1/auth/logout", headers=auth).status_code == 200
    assert client.get("/api/v1/auth/me", headers=auth).status_code == 401

def test_tokens_can_be_listed_and_revoked(client, auth):
    second = login(client, "owner").get_json()["token"]
    listed = client.get("/api/v1/auth/tokens", headers=auth).get_json()["tokens"]
    assert len(listed) == 2
    other = next(token for token in listed if not token["current"])
    assert client.delete(f"/api/v1/auth/tokens/{other['id']}", headers=auth).status_code == 200
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {second}"}).status_code == 401

# --- Library ---

def test_list_shape_and_paging(client, auth):
    body = client.get("/api/v1/manga?list=all&limit=1", headers=auth).get_json()
    assert body["total"] == 2
    assert body["next_offset"] == 1
    item = body["items"][0]
    assert item["title"] == "Alpha"
    assert item["total_chapters"] == 2
    # ?v= changes when an admin picks another cover, because covers are cached for days
    assert item["cover_url"].startswith(f"/api/v1/manga/{item['id']}/cover?v=")
    assert item["progress"] == 0.0

    body = client.get("/api/v1/manga?list=all&limit=1&offset=1", headers=auth).get_json()
    assert body["items"][0]["title"] == "Beta"
    assert body["next_offset"] is None

    assert item["release_year"] == 2019

    assert client.get("/api/v1/manga?list=bogus", headers=auth).status_code == 400

def titles(client, auth, list_name):
    return [item["title"] for item in client.get(f"/api/v1/manga?list={list_name}", headers=auth).get_json()["items"]]

def test_newest_sorts_by_release_year_with_unknown_last(client, auth):
    assert titles(client, auth, "newest") == ["Alpha", "Beta"]
    assert titles(client, auth, "newest&sort=asc") == ["Alpha", "Beta"]

def test_new_volume_moves_manga_to_top_of_updated(app, client, auth):
    assert titles(client, auth, "updated") == ["Beta", "Alpha"]  # Beta was scanned after Alpha

    time.sleep(0.01)
    add_volume(app.config["TEST_LIBRARY"], "Alpha", "Alpha v03 (2021) (Digital).cbz")
    scan(app, app.config["TEST_LIBRARY"])

    assert titles(client, auth, "updated") == ["Alpha", "Beta"]
    alpha = manga_id_by_title(client, auth, "Alpha")
    info = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()
    assert len(info["chapters"]) == 3
    assert info["release_year"] == 2019

def test_scan_without_new_content_changes_nothing(app, client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    before = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["last_updated"]
    scan(app, app.config["TEST_LIBRARY"])
    assert client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["last_updated"] == before

def test_upgrading_an_old_database_adds_columns_and_years(app):
    with app.app_context():
        with db.session.get_bind().begin() as connection:
            connection.execute(text('ALTER TABLE manga DROP COLUMN release_year'))
            connection.execute(text('ALTER TABLE manga DROP COLUMN last_updated'))
        db.session.remove()
        add_missing_columns()
        fill_missing_release_years()
        alpha = db.session.scalar(Manga.query.filter_by(title="Alpha").statement)
        assert alpha.release_year == 2019 and alpha.last_updated is None

def test_unread_and_random_lists(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"is_read": True})
    unread = client.get("/api/v1/manga?list=unread", headers=auth).get_json()
    assert [item["title"] for item in unread["items"]] == ["Beta"]
    shuffled = client.get("/api/v1/manga?list=random", headers=auth).get_json()
    assert sorted(item["title"] for item in shuffled["items"]) == ["Alpha", "Beta"]

def test_manga_info_and_chapter(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    info = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()
    assert [chapter["page_count"] for chapter in info["chapters"]] == [3, 3]
    assert info["resume"] == {"chapter": 1, "page": 1}

    chapter = client.get(f"/api/v1/manga/{alpha}/chapters/1", headers=auth).get_json()
    assert chapter["page_count"] == 3
    assert chapter["previous_chapter"] is None and chapter["next_chapter"] == 2
    assert chapter["pages"][0]["image_url"].startswith(f"/api/v1/manga/{alpha}/chapters/1/pages/1/image?v=")

    assert client.get(f"/api/v1/manga/{alpha}/chapters/9", headers=auth).status_code == 404
    assert client.get("/api/v1/manga/999", headers=auth).status_code == 404

def test_images_accept_header_or_query_token(client, auth, owner_token):
    alpha = manga_id_by_title(client, auth, "Alpha")
    beta = manga_id_by_title(client, auth, "Beta")

    cover = client.get(f"/api/v1/manga/{alpha}/cover", headers=auth)
    assert cover.status_code == 200 and cover.mimetype == "image/jpeg" and cover.data[:2] == bytes([0xFF, 0xD8])
    assert client.get(f"/api/v1/manga/{alpha}/cover?full=1", headers=auth).data == PNG
    assert client.get(f"/api/v1/manga/{alpha}/chapters/2/pages/3/image?t={owner_token}").data == PNG
    assert client.get(f"/api/v1/manga/{beta}/chapters/1/pages/2/image?t={owner_token}").data == PNG
    assert client.get(f"/api/v1/manga/{alpha}/cover").status_code == 401

def small_jpeg():
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 4, 4), False)
    pixmap.clear_with(200)
    return pixmap.tobytes("jpg")

WEBP = base64.b64decode("UklGRhoAAABXRUJQVlA4TA0AAAAvAAAAEAcQERGIiP4HAA==")
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")

@pytest.mark.parametrize("ext, mimetype, data", [
    (".png", "image/png", PNG),
    (".jpg", "image/jpeg", small_jpeg()),
    (".jpeg", "image/jpeg", small_jpeg()),
    (".jfif", "image/jpeg", small_jpeg()),
    (".gif", "image/gif", GIF),
    (".webp", "image/webp", WEBP), # MuPDF can't decode WebP, so the cover is the original image
])
def test_image_types_and_uppercase_extensions(app, client, auth, ext, mimetype, data):
    library = app.config["TEST_LIBRARY"]
    os.makedirs(os.path.join(library, "Gamma"))
    with zipfile.ZipFile(os.path.join(library, "Gamma", "Gamma v01.CBZ"), "w") as archive:
        archive.writestr(f"page001{ext}", data)
        archive.writestr(f"page002{ext.upper()}", data)
    delta_chapter = os.path.join(library, "Delta", "Chapter 1")
    os.makedirs(delta_chapter)
    with open(os.path.join(delta_chapter, f"1{ext}"), "wb") as image:
        image.write(data)
    scan(app, library)

    for title, pages in (("Gamma", 2), ("Delta", 1)):
        manga = manga_id_by_title(client, auth, title)
        cover = client.get(f"/api/v1/manga/{manga}/cover", headers=auth)
        assert cover.status_code == 200
        if ext == ".webp":
            assert cover.mimetype == "image/webp" and cover.data == WEBP
        else:
            assert cover.mimetype == "image/jpeg" and cover.data[:2] == bytes([0xFF, 0xD8])
        for page_number in range(1, pages + 1):
            page = client.get(f"/api/v1/manga/{manga}/chapters/1/pages/{page_number}/image", headers=auth)
            assert page.status_code == 200 and page.mimetype == mimetype and page.data == data

def test_query_token_only_works_for_images(client, auth, owner_token):
    assert client.get(f"/api/v1/auth/me?t={owner_token}").status_code == 401

def test_progress_persists_and_last_page_marks_read(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    response = client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": 1, "page": 3})
    assert response.status_code == 200

    info = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()
    assert info["resume"] == {"chapter": 1, "page": 3}
    assert info["progress"] == 0.5

    history = client.get("/api/v1/manga?list=history", headers=auth).get_json()["items"]
    assert [item["id"] for item in history] == [alpha]

    client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": 2, "page": 3})
    info = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()
    assert info["user"]["is_read"] is True
    assert info["progress"] == 1.0

    bad = client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": 1, "page": 99})
    assert bad.status_code == 404
    bad = client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": "1"})
    assert bad.status_code == 400

def test_offline_progress_older_than_saved_position_is_not_applied(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    progress = lambda body: client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json=body)
    # Read online just now: chapter 2, page 2
    assert progress({"chapter": 2, "page": 2}).status_code == 200

    # A queue from a phone that read chapter 1 earlier arrives later
    stale = progress({"chapter": 1, "page": 3, "read_at": "2020-01-01T10:00:00.000Z"})
    assert stale.status_code == 200
    info = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()
    assert info["resume"] == {"chapter": 2, "page": 2}
    # Its last page still counts: the chapter was read
    assert next(chapter for chapter in info["chapters"] if chapter["number"] == 1)["is_read"] is True

    # A newer offline position wins, and a time in the future is treated as now
    assert progress({"chapter": 2, "page": 1, "read_at": "2999-01-01T00:00:00Z"}).status_code == 200
    assert client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["resume"] == {"chapter": 2, "page": 1}
    # ...so an online save right after still goes through
    assert progress({"chapter": 1, "page": 1}).status_code == 200
    assert client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["resume"] == {"chapter": 1, "page": 1}

    assert progress({"chapter": 1, "page": 1, "read_at": 5}).status_code == 400

def test_offline_progress_is_applied_on_first_open(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    response = client.put(f"/api/v1/manga/{alpha}/progress", headers=auth,
                          json={"chapter": 1, "page": 2, "read_at": "2020-01-01T10:00:00Z"})
    assert response.status_code == 200
    info = client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()
    assert info["resume"] == {"chapter": 1, "page": 2}
    assert info["user"]["last_seen"].startswith("2020-01-01 10:00:00")

def test_state_toggles_feed_lists(client, auth):
    beta = manga_id_by_title(client, auth, "Beta")
    user = client.put(f"/api/v1/manga/{beta}/state", headers=auth, json={"is_favorite": True, "is_queued": True}).get_json()["user"]
    assert user["is_favorite"] and user["is_queued"] and not user["is_read"]

    assert [i["id"] for i in client.get("/api/v1/manga?list=favorites", headers=auth).get_json()["items"]] == [beta]
    assert [i["id"] for i in client.get("/api/v1/manga?list=queued", headers=auth).get_json()["items"]] == [beta]

    client.put(f"/api/v1/manga/{beta}/state", headers=auth, json={"is_favorite": False})
    assert client.get("/api/v1/manga?list=favorites", headers=auth).get_json()["items"] == []
    assert client.get("/api/v1/manga?list=queued", headers=auth).get_json()["total"] == 1

def test_ratings_are_personal_with_an_average(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    beta = manga_id_by_title(client, auth, "Beta")
    response = client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"rating": 8})
    assert response.get_json()["rating"] == {"mine": 8, "average": 8.0, "count": 1}

    # Registering while signed in as the owner creates an approved account
    client.post("/api/v1/auth/register", headers=auth, json={"username": "reader", "password": PASSWORD})
    reader = {"Authorization": f"Bearer {login(client, 'reader').get_json()['token']}"}
    client.put(f"/api/v1/manga/{alpha}/state", headers=reader, json={"rating": 5})

    info = client.get(f"/api/v1/manga/{alpha}", headers=reader).get_json()
    assert info["rating"] == {"mine": 5, "average": 6.5, "count": 2}
    item = [i for i in client.get("/api/v1/manga?list=all", headers=reader).get_json()["items"] if i["id"] == alpha][0]
    assert item["rating"] == {"average": 6.5, "count": 2}

    rated = client.get("/api/v1/manga?list=rated", headers=auth).get_json()["items"]
    assert [i["id"] for i in rated] == [alpha]

    for bad in (0, 11, 7.5, "9", True):
        assert client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"rating": bad}).status_code == 400
    cleared = client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"rating": None}).get_json()
    assert cleared["rating"] == {"mine": None, "average": 5.0, "count": 1}

def test_chapters_can_be_marked_read_one_at_a_time(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    read = lambda: [c["is_read"] for c in client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["chapters"]]
    assert read() == [False, False]

    # Reaching a chapter's last page marks it read, but not the series
    client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": 1, "page": 3})
    assert read() == [True, False]
    assert client.get(f"/api/v1/manga/{alpha}", headers=auth).get_json()["user"]["is_read"] is False

    # Marking the remaining chapter finishes the series; unmarking one reopens it
    response = client.put(f"/api/v1/manga/{alpha}/chapters/state", headers=auth, json={"chapters": [2], "is_read": True})
    assert response.get_json()["read_chapters"] == [1, 2]
    assert response.get_json()["user"]["is_read"] is True
    response = client.put(f"/api/v1/manga/{alpha}/chapters/state", headers=auth, json={"chapters": [1], "is_read": False})
    assert response.get_json()["user"]["is_read"] is False
    assert read() == [False, True]

    # The series-wide switches apply to every chapter
    client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"is_read": True})
    assert read() == [True, True]
    client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"is_read": False, "reset": True})
    assert read() == [False, False]

    assert client.put(f"/api/v1/manga/{alpha}/chapters/state", headers=auth, json={"chapters": [9], "is_read": True}).status_code == 404
    assert client.put(f"/api/v1/manga/{alpha}/chapters/state", headers=auth, json={"chapters": [], "is_read": True}).status_code == 400
    assert client.put(f"/api/v1/manga/{alpha}/chapters/state", headers=auth, json={"chapters": [1], "is_read": "yes"}).status_code == 400

def test_search_and_random(client, auth):
    results = client.get("/api/v1/manga/search?q=alpha", headers=auth).get_json()
    assert [item["title"] for item in results["items"]] == ["Alpha"]
    assert client.get("/api/v1/manga/search?q=", headers=auth).get_json()["total"] == 0

    alpha = manga_id_by_title(client, auth, "Alpha")
    client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"is_read": True})
    beta = manga_id_by_title(client, auth, "Beta")
    for _ in range(5):
        assert client.get("/api/v1/manga/random?unread=1", headers=auth).get_json()["id"] == beta

def test_tags(client, auth):
    assert client.get("/api/v1/tags", headers=auth).get_json() == {"tags": []}

# --- CORS ---

def test_cors_preflight_for_app_origin(client):
    response = client.options("/api/v1/manga", headers={
        "Origin": "capacitor://localhost",
        "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "Authorization",
    })
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "capacitor://localhost"

def test_cors_allows_every_method_the_app_uses(client):
    for method in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        response = client.options("/api/v1/manga/1", headers={
            "Origin": "http://localhost",
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": "Authorization, Content-Type",
        })
        assert method in response.headers.get("Access-Control-Allow-Methods", ""), method

def test_cors_rejects_unknown_origin(client):
    response = client.get("/api/v1/server/info", headers={"Origin": "https://evil.example"})
    assert "Access-Control-Allow-Origin" not in response.headers

def test_cors_headers_on_401_so_app_can_read_it(client):
    response = client.get("/api/v1/manga", headers={"Origin": "https://localhost"})
    assert response.status_code == 401
    assert response.headers["Access-Control-Allow-Origin"] == "https://localhost"

# --- Old UI keeps working ---

def test_old_cookie_login_and_api(client):
    register(client, "owner")
    response = client.post("/login", data={"username": "owner", "password": PASSWORD})
    assert response.status_code == 302

    titles = client.get("/api/fetch-titles?sort=asc").get_json()
    assert [title["title"] for title in titles] == ["Alpha", "Beta"]

    alpha = titles[0]["id"]
    assert client.post("/api/user/manga/progress", data={"manga_id": alpha, "chapter_number": 1, "page_number": 2}).status_code == 200
    assert [t["id"] for t in client.get("/api/fetch-history").get_json()] == [alpha]
    fav = client.post(f"/api/user/manga/favorite?manga_id={alpha}", data={"is_fav": "true"}).get_json()
    assert fav["is_favorite"] is True
    assert client.get("/api/fetch-search?q=beta").get_json()[0]["title"] == "Beta"
    assert client.get("/manga/all").status_code == 200

def test_old_api_still_redirects_when_logged_out(client):
    register(client, "owner")
    assert client.get("/api/fetch-titles").status_code == 302

def test_old_register_page_creates_owner(client):
    response = client.post("/register", data={"username": "boss", "password": PASSWORD})
    assert response.status_code == 302
    assert client.post("/login", data={"username": "boss", "password": PASSWORD}).status_code == 302

def test_reading_list_leaves_out_finished_series(client, auth):
    alpha = manga_id_by_title(client, auth, "Alpha")
    beta = manga_id_by_title(client, auth, "Beta")
    reading = lambda: [item["id"] for item in client.get("/api/v1/manga?list=reading", headers=auth).get_json()["items"]]
    client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": 1, "page": 2})
    client.put(f"/api/v1/manga/{beta}/progress", headers=auth, json={"chapter": 1, "page": 1})
    assert reading() == [beta, alpha]  # Most recently read first

    # Finishing Alpha takes it off "reading", but it stays in the history
    client.put(f"/api/v1/manga/{alpha}/progress", headers=auth, json={"chapter": 2, "page": 3})
    assert reading() == [beta]
    history = client.get("/api/v1/manga?list=history", headers=auth).get_json()["items"]
    assert alpha in [item["id"] for item in history]

    # Marking it unread brings it back
    client.put(f"/api/v1/manga/{alpha}/state", headers=auth, json={"is_read": False})
    assert alpha in reading()

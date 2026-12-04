""".mp4 files in chapter folders are pages: served with seeking, never a cover, and they keep a series from being crunched."""
import os

import pytest

from conftest import PASSWORD, PNG, scan

# Not a playable video; the server only looks at the name
VIDEO = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 4

def manga_id(client, auth, title):
    items = client.get("/api/v1/manga?list=all", headers=auth).get_json()["items"]
    return next(item["id"] for item in items if item["title"] == title)

def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as file:
        file.write(data)

@pytest.fixture
def gamma(app, client, auth):
    """Gamma: one folder chapter whose first page is a video, then an image."""
    library = app.config["TEST_LIBRARY"]
    write(os.path.join(library, "Gamma", "Chapter 1", "01.MP4"), VIDEO)
    write(os.path.join(library, "Gamma", "Chapter 1", "02.png"), PNG)
    scan(app, library)
    return manga_id(client, auth, "Gamma")

def test_video_files_are_pages(client, auth, gamma):
    chapter = client.get(f"/api/v1/manga/{gamma}/chapters/1", headers=auth).get_json()
    assert chapter["page_count"] == 2
    assert [page["kind"] for page in chapter["pages"]] == ["video", "image"]

def test_video_pages_can_be_seeked(client, auth, gamma):
    url = f"/api/v1/manga/{gamma}/chapters/1/pages/1/image"
    response = client.get(url, headers={**auth, "Range": "bytes=10-19"})
    assert response.status_code == 206
    assert response.mimetype == "video/mp4"
    assert response.data == VIDEO[10:20]

def test_a_video_is_never_the_cover(client, auth, gamma):
    response = client.get(f"/api/v1/manga/{gamma}/cover", headers=auth)
    assert response.status_code == 200 and response.mimetype.startswith("image/")
    full = client.get(f"/api/v1/manga/{gamma}/cover?full=1", headers=auth)
    assert full.mimetype == "image/png" and full.data == PNG

def test_series_with_videos_cant_be_crunched(client, auth, gamma):
    repack = client.get(f"/api/v1/manga/{gamma}", headers=auth).get_json()["repack"]
    assert repack["crunchable"] == 0 and "video" in repack["crunch_blocked"]
    response = client.post(f"/api/v1/manga/{gamma}/crunch", headers=auth, json={})
    assert response.status_code == 400 and response.get_json()["error"]["code"] == "nothing_to_do"

    preview = client.post("/api/v1/library/crunch/preview", headers=auth, json={}).get_json()
    assert gamma not in [item["id"] for item in preview["series"]]
    assert any(item["id"] == gamma and "video" in item["reason"] for item in preview["skipped"])
    # Image-only series are still offered
    assert manga_id(client, auth, "Beta") in [item["id"] for item in preview["series"]]

def test_classic_reader_and_covers(client, auth, gamma):
    client.post("/login", data={"username": "owner", "password": PASSWORD})
    page = client.get(f"/manga/{gamma}/1/1").get_data(as_text=True)
    assert "<video" in page and "<img id=\"page-image\"" not in page
    assert "<img id=\"page-image\"" in client.get(f"/manga/{gamma}/1/2").get_data(as_text=True)
    cover = client.get(f"/manga/manga-cover/{gamma}")
    assert cover.mimetype == "image/png" and cover.data == PNG
    assert client.get(f"/manga/manga-cover/{gamma}/1").data == PNG

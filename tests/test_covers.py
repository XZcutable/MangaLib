"""Covers: the default (first image, else a video frame), and an admin's choice of page, frame or upload."""
import os

import av
import pytest

from conftest import PASSWORD, PNG, scan

def manga_id(client, auth, title):
    items = client.get("/api/v1/manga?list=all", headers=auth).get_json()["items"]
    return next(item["id"] for item in items if item["title"] == title)

def write_video(path, seconds=2, fps=10, width=64, height=96):
    """A real .mp4 whose frames get brighter over time, so frames from different moments can be told apart."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with av.open(path, "w") as container:
        stream = container.add_stream("mpeg4", rate=fps)
        stream.width, stream.height, stream.pix_fmt = width, height, "yuv420p"
        for index in range(seconds * fps):
            shade = int(255 * index / (seconds * fps - 1))
            frame = av.VideoFrame(width, height, "rgb24")
            plane = frame.planes[0]
            plane.update(bytes([shade]) * (plane.line_size * height))
            for packet in stream.encode(frame):
                container.mux(packet)
        for packet in stream.encode():
            container.mux(packet)

def brightness(jpeg: bytes) -> int:
    import pymupdf
    pixmap = pymupdf.Pixmap(jpeg)
    return pixmap.pixel(pixmap.width // 2, pixmap.height // 2)[0]

@pytest.fixture
def clips(app, client, auth):
    """Clips: one chapter of two video pages and nothing else."""
    library = app.config["TEST_LIBRARY"]
    for name in ("01.mp4", "02.mp4"):
        write_video(os.path.join(library, "Clips", "Chapter 1", name))
    scan(app, library)
    return manga_id(client, auth, "Clips")

def cover(client, auth, manga, full=False):
    response = client.get(f"/api/v1/manga/{manga}/cover{'?full=1' if full else ''}", headers=auth)
    assert response.status_code == 200
    return response

def test_video_only_series_get_a_frame_as_cover(client, auth, clips):
    thumbnail = cover(client, auth, clips)
    assert thumbnail.mimetype == "image/jpeg" and thumbnail.data[:2] == b"\xff\xd8"
    full = cover(client, auth, clips, full=True)
    assert full.mimetype == "image/jpeg"
    # A little into the video, not the first (darkest) frame
    assert brightness(full.data) > 10
    assert client.get(f"/api/v1/manga/{clips}", headers=auth).get_json()["cover"] == {"kind": "default", "video_frames": True}

def test_admin_picks_a_video_frame(client, auth, clips):
    url = f"/api/v1/manga/{clips}/cover"
    before = client.get(f"/api/v1/manga/{clips}", headers=auth).get_json()["cover_url"]
    response = client.put(url, headers=auth, json={"chapter": 1, "page": 2, "time": 1.8})
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["cover"] == {"kind": "page", "chapter": 1, "page": 2, "time": 1.8, "video_frames": True}
    # A new URL, so apps don't keep the old cover from their cache
    assert response.get_json()["cover_url"] != before
    assert brightness(cover(client, auth, clips, full=True).data) > 200  # Near the (bright) end
    client.put(url, headers=auth, json={"chapter": 1, "page": 2, "time": 0})
    assert brightness(cover(client, auth, clips, full=True).data) < 40
    assert cover(client, auth, clips).mimetype == "image/jpeg"

def test_admin_picks_an_image_page_and_resets(client, auth):
    beta = manga_id(client, auth, "Beta")
    url = f"/api/v1/manga/{beta}/cover"
    assert client.put(url, headers=auth, json={"chapter": 1, "page": 9}).status_code == 400
    assert client.put(url, headers=auth, json={"chapter": "1", "page": 2}).status_code == 400
    assert client.put(url, headers=auth, json={"chapter": 1, "page": 2}).get_json()["cover"]["kind"] == "page"
    assert cover(client, auth, beta, full=True).data == PNG
    assert client.delete(url, headers=auth).get_json()["cover"]["kind"] == "default"

def test_upload_a_cover(app, client, auth):
    beta = manga_id(client, auth, "Beta")
    url = f"/api/v1/manga/{beta}/cover"
    import io, pymupdf
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 40, 60), False)
    pixmap.set_rect(pixmap.irect, (250, 10, 10))
    upload = pixmap.tobytes("png")

    bad = client.post(url, headers=auth, data={"image": (io.BytesIO(b"not an image"), "x.png")})
    assert bad.status_code == 400 and bad.get_json()["error"]["code"] == "bad_image"
    response = client.post(url, headers=auth, data={"image": (io.BytesIO(upload), "cover.png")})
    assert response.status_code == 200 and response.get_json()["cover"]["kind"] == "upload"
    full = cover(client, auth, beta, full=True)
    assert full.mimetype == "image/png" and full.data == upload
    assert cover(client, auth, beta).mimetype == "image/jpeg"
    stored = os.listdir(os.path.join(os.path.dirname(app.config["DATABASE_PATH"]), "covers-custom"))
    assert len(stored) == 1

    # Choosing something else deletes the uploaded file
    client.delete(url, headers=auth)
    assert os.listdir(os.path.join(os.path.dirname(app.config["DATABASE_PATH"]), "covers-custom")) == []

def test_covers_are_admin_only(client, auth):
    client.post("/api/v1/auth/register", headers=auth, json={"username": "reader", "password": PASSWORD})
    token = client.post("/api/v1/auth/login", json={"username": "reader", "password": PASSWORD, "device": "t"}).get_json()["token"]
    reader = {"Authorization": f"Bearer {token}"}
    beta = manga_id(client, auth, "Beta")
    assert client.put(f"/api/v1/manga/{beta}/cover", headers=reader, json={"chapter": 1, "page": 2}).status_code == 403
    assert client.delete(f"/api/v1/manga/{beta}/cover", headers=reader).status_code == 403

def test_classic_cover_of_a_video_only_series(client, auth, clips):
    client.post("/login", data={"username": "owner", "password": PASSWORD})
    response = client.get(f"/manga/manga-cover/{clips}")
    assert response.mimetype == "image/jpeg" and response.data[:2] == b"\xff\xd8"
    assert client.get(f"/manga/manga-cover/{clips}/1").mimetype == "image/jpeg"

"""Series covers.

By default a series' cover is its first image page; a series of only video pages uses a frame of its first video.
Admins can choose another: any page, a moment of a video page, or an uploaded image. The choice is saved in
Manga.cover as JSON ({"kind": "page", "chapter": 2, "page": 5, "time": 1.5} or {"kind": "upload", "file": ...});
uploads live in COVER_PATH (default <database folder>/covers-custom). A chosen page that no longer exists
(e.g. after a rescan) falls back to the default.

Video frames are read with PyAV. Without it, video pages simply can't be covers.
"""
import hashlib, io, json, os, secrets, time
from dataclasses import dataclass
from typing import Callable, Optional

import pymupdf
from flask import current_app
from sqlalchemy import select

from ..database import db
from ..helpers import is_video
from ..models import Chapter, Manga, Page
from . import logbuffer

try:
    import av
except ImportError:  # Covers still work, minus video frames
    av = None

# Part of every cover URL's ?v=, so changing it makes every app fetch covers again (they're cached for days)
COVER_REVISION = "2"
UPLOAD_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
FRAME_QUALITY = 90

@dataclass
class Source:
    """Where a cover comes from. `read()` gives its full-size bytes; `modified` is for the thumbnail cache."""
    kind: str  # "image", "video" or "upload"
    read: Callable[[], Optional[bytes]]
    modified_path: str
    mimetype: Optional[str] = None  # Only for uploads; images are served by the page route
    page: Optional[Page] = None
    time: Optional[float] = None

# --- Video frames ---

def video_frames_supported() -> bool:
    return av is not None

def default_frame_time(duration: Optional[float]) -> float:
    """A moment a little into the video: the very first frame is often black."""
    return min(duration * 0.1, 2.0) if duration else 0.0

def video_frame(path: str, at: Optional[float] = None) -> Optional[bytes]:
    """A JPEG of the frame at `at` seconds (None: a little into the video), or None when it can't be read.
    A time past the end gives the last frame."""
    if av is None:
        return None
    try:
        with av.open(path) as container:
            stream = next(iter(container.streams.video), None)
            if stream is None:
                return None
            duration = None
            if stream.duration and stream.time_base:
                duration = float(stream.duration * stream.time_base)
            elif container.duration:
                duration = container.duration / av.time_base
            target = default_frame_time(duration) if at is None else max(0.0, float(at))
            if duration:
                target = min(target, max(0.0, duration - 0.05))
            if target > 0 and stream.time_base:
                container.seek(int(target / stream.time_base), stream=stream, backward=True, any_frame=False)
            chosen = None
            for frame in container.decode(stream):
                chosen = frame
                if frame.time is None or frame.time >= target - 0.001:
                    break
            return _jpeg(chosen) if chosen is not None else None
    except Exception as error:  # PyAV raises its own error types for damaged or unsupported files
        logbuffer.logger("covers").warning("Couldn't read a frame of %s: %s", path, error)
        return None

def _jpeg(frame) -> bytes:
    rgb = frame.reformat(format="rgb24")
    width, height = rgb.width, rgb.height
    plane = rgb.planes[0]
    data = bytes(plane)
    row = width * 3
    if plane.line_size != row:  # Rows can be padded
        data = b"".join(data[y * plane.line_size:y * plane.line_size + row] for y in range(height))
    return pymupdf.Pixmap(pymupdf.csRGB, width, height, data, 0).tobytes("jpg", jpg_quality=FRAME_QUALITY)

# --- Working out the cover ---

def _page_path(page: Page) -> str:
    chapter = page.chapter
    return chapter.path if chapter.archive_type else os.path.join(chapter.path, page.file_name)

def _page_source(page: Page, at: Optional[float] = None) -> Source:
    from .thumbnails import read_page_bytes
    if is_video(page.file_name):
        path = _page_path(page)
        return Source("video", lambda: video_frame(path, at), path, page=page, time=at)
    return Source("image", lambda: read_page_bytes(page), _page_path(page), page=page)

def setting(manga: Manga) -> Optional[dict]:
    if not manga.cover:
        return None
    try:
        value = json.loads(manga.cover)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None

def default_page(manga: Manga, chapter: Optional[Chapter] = None) -> Optional[Page]:
    """The first image page (of `chapter`, or of the series), else the first video page when frames can be read."""
    query = select(Page).where(Page.manga_id == manga.id)
    if chapter is not None:
        query = query.where(Page.chapter_number == chapter.number)
    first_video = None
    for page in db.session.scalars(query.order_by(Page.chapter_number, Page.number)):
        if not is_video(page.file_name):
            return page
        if first_video is None:
            first_video = page
    return first_video if video_frames_supported() else None

def resolve(manga: Manga) -> Optional[Source]:
    """The series' cover: the admin's choice when it still exists, else the default."""
    chosen = setting(manga)
    if chosen and chosen.get("kind") == "upload":
        path = os.path.join(folder(), str(chosen.get("file", "")))
        if os.path.isfile(path):
            def read():
                with open(path, "rb") as file:
                    return file.read()
            return Source("upload", read, path, mimetype=chosen.get("mimetype") or "image/jpeg")
    elif chosen and chosen.get("kind") == "page":
        page = db.session.get(Page, {"number": chosen.get("page"), "manga_id": manga.id,
                                     "chapter_number": chosen.get("chapter")})
        if page is not None and (not is_video(page.file_name) or video_frames_supported()):
            return _page_source(page, chosen.get("time"))
    page = default_page(manga)
    return _page_source(page) if page is not None else None

def chapter_source(manga: Manga, chapter: Chapter) -> Optional[Source]:
    """A chapter's thumbnail (the classic UI's chapter grid)."""
    page = default_page(manga, chapter)
    return _page_source(page) if page is not None else None

def version(cover: Optional[str]) -> str:
    """For the cover URL's ?v=: changes whenever the choice does."""
    return hashlib.sha1(f"{COVER_REVISION}:{cover or ''}".encode("utf-8")).hexdigest()[:8]

def as_json(manga: Manga) -> dict:
    """The admin's choice, for the Manage panel. kind "default" when there's none."""
    chosen = setting(manga) or {}
    kind = chosen.get("kind") if chosen.get("kind") in ("page", "upload") else "default"
    data = {"kind": kind, "video_frames": video_frames_supported()}
    if kind == "page":
        data.update({key: chosen.get(key) for key in ("chapter", "page", "time")})
    return data

# --- Changing it ---

def folder() -> str:
    path = current_app.config.get("COVER_PATH")
    if not path:
        database = current_app.config.get("DATABASE_PATH")
        base = os.path.dirname(os.path.abspath(str(database))) if database else current_app.instance_path
        path = os.path.join(base, "covers-custom")
    return str(path)

def _save(manga: Manga, value: Optional[dict]):
    old = setting(manga)
    manga.cover = json.dumps(value, sort_keys=True) if value else None
    db.session.commit()
    if old and old.get("kind") == "upload":
        _remove_upload(old.get("file"))

def _remove_upload(name):
    if not name or os.path.basename(str(name)) != name:
        return
    try:
        os.remove(os.path.join(folder(), name))
    except OSError:
        pass

def choose_page(manga: Manga, chapter: int, page: int, at: Optional[float] = None) -> Optional[str]:
    """A page as the cover; for a video page, the frame at `at` seconds. Returns an error message, or None."""
    row = db.session.get(Page, {"number": page, "manga_id": manga.id, "chapter_number": chapter})
    if row is None:
        return f"Chapter {chapter} has no page {page}"
    value = {"kind": "page", "chapter": chapter, "page": page}
    if is_video(row.file_name):
        if not video_frames_supported():
            return "This server can't read video frames (PyAV isn't installed)"
        at = 0.0 if at is None else at
        if video_frame(_page_path(row), at) is None:
            return "Couldn't read a frame of that video"
        value["time"] = round(float(at), 3)
    _save(manga, value)
    return None

def upload(manga: Manga, data: bytes) -> Optional[str]:
    """An uploaded image as the cover. Returns an error message, or None."""
    from .feedback import image_type
    if len(data) > MAX_UPLOAD_BYTES:
        return f"The image can be up to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"
    content_type = image_type(data[:16])
    if content_type not in UPLOAD_TYPES:
        return "The cover must be a PNG, JPEG or WebP image"
    os.makedirs(folder(), exist_ok=True)
    name = f"{manga.id}-{secrets.token_hex(8)}{UPLOAD_TYPES[content_type]}"
    with open(os.path.join(folder(), name), "wb") as file:
        file.write(data)
    _save(manga, {"kind": "upload", "file": name, "mimetype": content_type})
    return None

def reset(manga: Manga):
    _save(manga, None)

def forget(manga: Manga, cache_dir: str):
    """When a series is removed: its uploaded cover and cached thumbnails go too (ids can be reused)."""
    chosen = setting(manga)
    if chosen and chosen.get("kind") == "upload":
        _remove_upload(chosen.get("file"))
    _remove_thumbnails(manga.id, cache_dir)

# --- Thumbnails ---

def _remove_thumbnails(manga_id: int, cache_dir: str, keep: Optional[str] = None):
    try:
        names = os.listdir(cache_dir)
    except OSError:
        return
    for name in names:
        if (name == f"{manga_id}.jpg" or name.startswith(f"{manga_id}-")) and name != keep:
            try:
                os.remove(os.path.join(cache_dir, name))
            except OSError:
                pass

def thumbnail_path(manga: Manga, source: Source, cache_dir: str) -> Optional[str]:
    """A cached small JPEG of the cover, made when missing or older than its source."""
    from .thumbnails import make_thumbnail
    try:
        source_modified = os.path.getmtime(source.modified_path)
    except OSError:
        return None
    name = f"{manga.id}-{version(manga.cover)}.jpg"
    path = os.path.join(cache_dir, name)
    if os.path.isfile(path) and os.path.getmtime(path) >= source_modified:
        return path

    data = source.read()
    thumbnail = make_thumbnail(data) if data else None
    if thumbnail is None:
        return None
    os.makedirs(cache_dir, exist_ok=True)
    temp_path = f"{path}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    with open(temp_path, "wb") as file:
        file.write(thumbnail)
    os.replace(temp_path, path)  # Readers never see a half-written file
    _remove_thumbnails(manga.id, cache_dir, keep=name)  # Older choices' thumbnails
    return path

def full_image(source: Source) -> Optional[tuple[bytes, str]]:
    """Full-size (bytes, mimetype) for a video frame or upload. Image pages are served by the page route."""
    data = source.read()
    if data is None:
        return None
    return data, "image/jpeg" if source.kind == "video" else source.mimetype

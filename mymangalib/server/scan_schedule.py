"""Scanning for new chapters on a schedule.

The owner sets how often every library folder is scanned (SCAN_INTERVAL in minutes, 0 = off, saved like the
other settings in server_settings) and can give a series its own interval (Manga.scan_interval), e.g. an
ongoing series checked every hour while the whole library is checked once a day. A series' own check counts
from whichever came last: its own check or the last library scan.

A background thread, started by child.py like the update checks, looks once a minute for what's due and
queues it as a job. Jobs run one at a time, so a scheduled scan never runs while a crunch, unpack or move is
changing the same files. Scheduled scans save each changed series straight away, so requests never wait
long on SQLite's write lock.
"""
import threading, time
from datetime import datetime, timedelta, timezone
from typing import Optional

from flask import Flask
from sqlalchemy import select

from ..database import db
from ..models import Manga, ServerSetting
from . import jobs, library_paths, logbuffer, scanner, server_settings

MIN_INTERVAL = 5
MAX_INTERVAL = 7 * 24 * 60
TICK_SECONDS = 60
STARTUP_DELAY = 60  # Let the startup scan and first visitors go first
LAST_LIBRARY_SCAN = "LAST_LIBRARY_SCAN"  # ServerSetting row: when every library folder was last scanned
JOB_KIND = "scan"

_started = False

def now() -> datetime:
    return datetime.now(timezone.utc)

def _parse(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)

def _latest(*times: Optional[datetime]) -> Optional[datetime]:
    known = [moment for moment in times if moment is not None]
    return max(known) if known else None

def _iso(moment: Optional[datetime]) -> Optional[str]:
    return moment.isoformat() if moment else None

def interval_problem(value) -> Optional[str]:
    """Why `value` can't be a scan interval in minutes, or None. 0 is off."""
    if isinstance(value, bool) or not isinstance(value, int) or (value != 0 and not MIN_INTERVAL <= value <= MAX_INTERVAL):
        return f"The scan interval must be 0 (off) or {MIN_INTERVAL} to {MAX_INTERVAL} minutes"
    return None

def library_interval() -> int:
    return server_settings.number("SCAN_INTERVAL")

def last_library_scan() -> Optional[datetime]:
    row = db.session.get(ServerSetting, LAST_LIBRARY_SCAN)
    return _parse(row.value) if row is not None else None

def mark_library_scanned(when: Optional[datetime] = None):
    """Every library folder was just scanned (by the schedule or the owner), so series checks count from it."""
    text = (when or now()).isoformat()
    row = db.session.get(ServerSetting, LAST_LIBRARY_SCAN)
    if row is None:
        db.session.add(ServerSetting(key=LAST_LIBRARY_SCAN, value=text))
    else:
        row.value = text
    db.session.commit()

def _next_check(last: Optional[datetime], interval: Optional[int]) -> Optional[datetime]:
    """When a check with this interval is next due; a check that never ran is due now. None when off."""
    if not interval:
        return None
    return last + timedelta(minutes=interval) if last else now()

def _is_due(last: Optional[datetime], interval: Optional[int], at: datetime) -> bool:
    return bool(interval) and (last is None or last + timedelta(minutes=interval) <= at)

def library_due(at: datetime) -> bool:
    return bool(library_paths.get_paths()) and _is_due(last_library_scan(), library_interval(), at)

def due_series(at: datetime) -> list[int]:
    """Series whose own interval has passed since they (or the whole library) were last checked."""
    library_last = last_library_scan()
    rows = db.session.execute(
        select(Manga.id, Manga.scan_interval, Manga.last_scanned).where(Manga.scan_interval > 0)
    ).all()
    return [manga_id for manga_id, interval, last in rows
            if _is_due(_latest(_parse(last), library_last), interval, at)]

def run_due() -> Optional[dict]:
    """Queues a scan of whatever is due. Returns the job, or None when nothing is due or a scan is already waiting.
    The library scan covers every series, so series that are due then are left to it."""
    if jobs.active_of_kind(JOB_KIND):
        return None
    at = now()
    whole_library = library_due(at)
    ids = [] if whole_library else due_series(at)
    if not whole_library and not ids:
        return None
    return jobs.submit(JOB_KIND, None, lambda job: _scan(whole_library, ids, job), total=0 if whole_library else len(ids))

def _scan(whole_library: bool, ids: list[int], job: dict) -> str:
    log = logbuffer.logger("scan")
    started = now()
    if whole_library:
        result = scanner.scan_library(library_paths.get_paths(), commit_each=True)
        mark_library_scanned(started)
        if result["added"] or result["updated"]:
            log.info("Scheduled scan: %s new series, %s with new chapters", result["added"], result["updated"])
        return f"Scanned the library: {result['added']} new, {result['updated']} with new chapters"

    changed = 0
    for manga_id in ids:
        manga = db.session.get(Manga, manga_id)
        if manga is None:
            continue
        try:
            if scanner.scan_series(manga):
                changed += 1
                log.info("Scheduled scan: new chapters in %s", manga.title)
            manga.last_scanned = started.isoformat()
            db.session.commit()
        except Exception:
            db.session.rollback()
            log.exception("Scheduled scan of %s failed", manga.title)
        job["done"] += 1
    return f"Checked {len(ids)} series: {changed} with new chapters"

# --- For the API ---

def library_json() -> dict:
    interval = library_interval()
    last = last_library_scan()
    return {
        "interval": interval,
        "last_scan": _iso(last),
        "next_scan": _iso(_next_check(last, interval)),
        # False under `flask run` or a plain WSGI server: only `mymangalib serve` runs the schedule
        "running": _started,
    }

def series_json(manga: Manga) -> dict:
    last = _latest(_parse(manga.last_scanned), last_library_scan())
    return {
        "interval": manga.scan_interval,
        "last_scan": _iso(last),
        "next_scan": _iso(_next_check(last, manga.scan_interval)),
        "running": _started,
    }

def set_series_interval(manga: Manga, interval: Optional[int]) -> Optional[str]:
    """None goes back to the library's schedule only. Returns an error message, or None."""
    if interval is not None:
        if problem := interval_problem(interval):
            return problem
        if interval == 0:
            interval = None
    manga.scan_interval = interval
    db.session.commit()
    return None

# --- Background thread ---

def start_background(app: Flask):
    """Only the served process runs it (mymangalib/child.py), not tests or `flask` commands."""
    global _started
    if _started:
        return
    _started = True

    def loop():
        time.sleep(STARTUP_DELAY)
        while True:
            try:
                with app.app_context():
                    run_due()
            except Exception:
                logbuffer.logger("scan").exception("Checking for scheduled scans failed")
            time.sleep(TICK_SECONDS)

    threading.Thread(target=loop, name="mymangalib-scan-schedule", daemon=True).start()

"""Library queries and per-user reading state, shared by the old /api routes and /api/v1."""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import Select, select, func

from ..database import db
from ..models import Manga, Chapter, Page, UserMangaData, UserChapterData
from ..constants import SQL
from ..queries import QUERY_FAVORITES, QUERY_HISTORY, QUERY_QUEUE
from .search import create_search_query

# "updated": most recently given new chapters or added. "newest": most recent release year first,
# manga without a year last. History, favorites and queued default to most recent first.
# "random" ignores sort and paging gives a new shuffle each time. "unread" is everything the user hasn't finished.
# "rated": rated manga only, highest average score first.
# "reading": the history without finished series (the home page's "Jump back in").
LISTS = ("all", "updated", "newest", "history", "reading", "favorites", "queued", "unread", "random", "rated")
DEFAULT_SORT = {"all": "asc", "updated": "desc", "newest": "desc", "history": "desc", "reading": "desc", "favorites": "desc", "queued": "desc", "unread": "asc", "random": "asc", "rated": "desc"}

RATING_MIN, RATING_MAX = 1, 10

def list_query(list_name: str, user_id: int, sort: Optional[str] = None) -> Select:
    """Returns a (id, title) query for one of LISTS. Raises ValueError for an unknown list."""
    if list_name not in LISTS:
        raise ValueError(f"Unknown list '{list_name}'")
    sort = sort if sort in SQL.ORDER else DEFAULT_SORT[list_name]

    if list_name == "all":
        return select(Manga.id, Manga.title).order_by(SQL.ORDER[sort](Manga.id))
    elif list_name == "updated":
        # Manga scanned before updates were tracked count from when they were added
        updated = func.coalesce(Manga.last_updated, Manga.date_uploaded)
        return select(Manga.id, Manga.title).order_by(SQL.ORDER[sort](updated), SQL.ORDER[sort](Manga.id))
    elif list_name == "newest":
        return (
            select(Manga.id, Manga.title)
            .order_by(SQL.ORDER[sort](Manga.release_year).nulls_last(), SQL.ORDER[sort](Manga.id))
        )
    elif list_name == "random":
        return select(Manga.id, Manga.title).order_by(func.random())
    elif list_name == "unread":
        return (
            select(Manga.id, Manga.title)
            .outerjoin(UserMangaData, (UserMangaData.manga_id == Manga.id) & (UserMangaData.user_id == user_id))
            .where((UserMangaData.is_read == None) | (~UserMangaData.is_read))
            .order_by(SQL.ORDER[sort](Manga.id))
        )
    elif list_name == "rated":
        average = (
            select(UserMangaData.manga_id, func.avg(UserMangaData.rating).label("average"))
            .where(UserMangaData.rating.is_not(None))
            .group_by(UserMangaData.manga_id)
            .subquery()
        )
        return (
            select(Manga.id, Manga.title)
            .join(average, average.c.manga_id == Manga.id)
            .order_by(SQL.ORDER[sort](average.c.average), Manga.title)
        )
    elif list_name == "history":
        return QUERY_HISTORY(user_id, sort)
    elif list_name == "reading":
        # QUERY_HISTORY already joins the user's UserMangaData row
        return QUERY_HISTORY(user_id, sort).where((UserMangaData.is_read == None) | (~UserMangaData.is_read))
    elif list_name == "favorites":
        return QUERY_FAVORITES(user_id, sort)
    else:
        return QUERY_QUEUE(user_id, sort)

def search_query(q: str, sort: Optional[str] = None) -> Select:
    sort = sort if sort in SQL.ORDER else "asc"
    return (
        select(create_search_query(q).subquery().alias("manga"))
        .order_by(SQL.ORDER[sort](Manga.id))
    )

def fetch(query: Select, offset: int, limit: int) -> list[dict]:
    """Runs a (id, title) query for one batch."""
    return db.session.execute_query(query.offset(offset).limit(limit), mappings=["id", "title"])

def count(query: Select) -> int:
    return db.session.scalar(select(func.count()).select_from(query.order_by(None).subquery()))

def random_id(user_id: int, unread_only: bool = False) -> Optional[int]:
    query = select(Manga.id).order_by(func.random())
    if unread_only:
        query = (
            query.outerjoin(UserMangaData, (UserMangaData.manga_id == Manga.id) & (UserMangaData.user_id == user_id))
            .where((UserMangaData.is_read == None) | (~UserMangaData.is_read))
        )
    return db.session.scalar(query.limit(1))

def chapter_page_counts(manga_id: int) -> dict[int, int]:
    """Page count per chapter number, without loading every Page row."""
    rows = db.session.execute(
        select(Page.chapter_number, func.count())
        .where(Page.manga_id == manga_id)
        .group_by(Page.chapter_number)
    ).all()
    return {chapter_number: page_count for chapter_number, page_count in rows}

def reading_state(user_id: int, manga_ids: list[int]) -> dict[int, dict]:
    """Per-manga user state for a batch of list results: chapter count, saved position and pages in that chapter."""
    if not manga_ids:
        return {}

    chapter_counts = dict(db.session.execute(
        select(Chapter.manga_id, func.count())
        .where(Chapter.manga_id.in_(manga_ids))
        .group_by(Chapter.manga_id)
    ).all())

    user_rows = db.session.scalars(
        select(UserMangaData).where(UserMangaData.user_id == user_id, UserMangaData.manga_id.in_(manga_ids))
    ).all()

    current_chapter_pages = dict(db.session.execute(
        select(UserMangaData.manga_id, func.count(Page.number))
        .join(Page, (Page.manga_id == UserMangaData.manga_id) & (Page.chapter_number == UserMangaData.current_chapter))
        .where(UserMangaData.user_id == user_id, UserMangaData.manga_id.in_(manga_ids))
        .group_by(UserMangaData.manga_id)
    ).all())

    details = {
        manga_id: (release_year, last_updated or date_uploaded, cover)
        for manga_id, release_year, last_updated, date_uploaded, cover in db.session.execute(
            select(Manga.id, Manga.release_year, Manga.last_updated, Manga.date_uploaded, Manga.cover)
            .where(Manga.id.in_(manga_ids))
        ).all()
    }

    ratings = rating_summaries(manga_ids)

    states = {
        manga_id: {
            "total_chapters": chapter_counts.get(manga_id, 0),
            "release_year": details.get(manga_id, (None, None, None))[0],
            "last_updated": details.get(manga_id, (None, None, None))[1],
            "cover": details.get(manga_id, (None, None, None))[2],  # The admin's choice, for the cover URL
            "rating": ratings.get(manga_id, EMPTY_RATING),
            "user": None,
        }
        for manga_id in manga_ids
    }
    for row in user_rows:
        states[row.manga_id]["user"] = row.toJson()
        states[row.manga_id]["progress"] = progress_fraction(
            row, states[row.manga_id]["total_chapters"], current_chapter_pages.get(row.manga_id, 0)
        )
    return states

EMPTY_RATING = {"average": None, "count": 0}

def rating_summaries(manga_ids: list[int]) -> dict[int, dict]:
    """Average score (one decimal) and number of ratings per manga. Unrated manga are left out."""
    rows = db.session.execute(
        select(UserMangaData.manga_id, func.avg(UserMangaData.rating), func.count(UserMangaData.rating))
        .where(UserMangaData.manga_id.in_(manga_ids), UserMangaData.rating.is_not(None))
        .group_by(UserMangaData.manga_id)
    ).all()
    return {manga_id: {"average": round(average, 1), "count": count} for manga_id, average, count in rows}

def rating_summary(manga_id: int) -> dict:
    return rating_summaries([manga_id]).get(manga_id, EMPTY_RATING)

def valid_rating(value) -> bool:
    return value is None or (isinstance(value, int) and not isinstance(value, bool) and RATING_MIN <= value <= RATING_MAX)

def read_chapters(user_id: int, manga_id: int) -> set[int]:
    return set(db.session.scalars(
        select(UserChapterData.chapter_number)
        .where(UserChapterData.user_id == user_id, UserChapterData.manga_id == manga_id, UserChapterData.is_read)
    ))

def _mark_chapters(user_id: int, manga_id: int, numbers, is_read: bool):
    """Sets the read mark on chapters without committing."""
    numbers = set(numbers)
    if not numbers:
        return
    existing = {
        row.chapter_number: row
        for row in db.session.scalars(
            select(UserChapterData).where(
                UserChapterData.user_id == user_id,
                UserChapterData.manga_id == manga_id,
                UserChapterData.chapter_number.in_(numbers),
            )
        )
    }
    now = db.getDatetimeISONow()
    for number in numbers:
        row = existing.get(number)
        if row is None:
            if not is_read:
                continue
            row = UserChapterData(user_id=user_id, manga_id=manga_id, chapter_number=number)
            db.session.add(row)
        if row.is_read != is_read or (is_read and row.read_when is None):
            row.is_read = is_read
            row.read_when = now if is_read else None

def set_chapters_read(user_id: int, manga: Manga, numbers: list[int], is_read: bool) -> Optional[UserMangaData]:
    """Marks chapters read or unread. Returns None if a number isn't a chapter of this manga.
    Reading every chapter marks the manga read, and unmarking any chapter clears that."""
    all_numbers = {chapter.number for chapter in manga.chapters}
    if not set(numbers) <= all_numbers:
        return None

    user_data: UserMangaData = db.UserMangaData.getOrCreate(user_id, manga)
    if user_data.new:
        db.session.add(user_data)
    _mark_chapters(user_id, manga.id, numbers, is_read)
    db.session.flush()

    if is_read and read_chapters(user_id, manga.id) >= all_numbers:
        user_data.is_read = True
        user_data.is_queued = False
    elif not is_read:
        user_data.is_read = False
    db.session.commit()
    return user_data

def progress_fraction(user_data: UserMangaData, total_chapters: int, pages_in_current_chapter: int) -> float:
    """0 to 1. Unopened manga are 0 and read manga are 1."""
    if user_data.is_read:
        return 1.0
    if user_data.last_seen is None or total_chapters <= 0:
        return 0.0
    within_chapter = user_data.current_page / pages_in_current_chapter if pages_in_current_chapter else 0
    return round(min(1.0, ((user_data.current_chapter - 1) + within_chapter) / total_chapters), 4)

def _parse_time(value) -> Optional[datetime]:
    """A stored last_seen or a client's ISO time (with "Z" or an offset) as an aware UTC datetime."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)

def save_progress(user_id: int, manga: Manga, chapter_number, page_number, read_at: Optional[str] = None) -> Optional[UserMangaData]:
    """Saves the reader position. Returns None when the chapter or page doesn't exist.
    Reaching the last page of the last chapter marks the manga read and takes it off the queue.

    `read_at` is when the page was read, for positions the app queued while offline. A position
    older than the saved one only marks its chapter read: it doesn't move the reader back."""
    chapter: Chapter = db.Chapter.fromManga(manga, chapter_number)
    if chapter is None:
        return None
    page: Page = db.Page.fromChapter(chapter, page_number)
    if page is None:
        return None

    user_data: UserMangaData = db.UserMangaData.getOrCreate(user_id, manga)
    if user_data.new:
        db.session.add(user_data)

    last_page = page.number >= len(chapter.pages)
    if last_page:
        _mark_chapters(user_id, manga.id, [chapter.number], True)

    now = datetime.now(timezone.utc)
    when = _parse_time(read_at)
    if when is not None:
        when = min(when, now)  # A phone clock ahead of the server's can't claim the future
        saved = _parse_time(user_data.last_seen)
        if saved is not None and saved > when:
            db.session.commit()
            return user_data

    user_data.current_chapter = chapter.number
    user_data.current_page = page.number
    # The time it was read, so a second device's queue can't push back a later position either
    user_data.last_seen = str(when or now)

    if chapter.number >= len(manga.chapters) and last_page:
        user_data.is_read = True
        user_data.is_queued = False
        user_data.current_page = 1

    db.session.commit()
    return user_data

UNCHANGED = object()

def update_state(user_id: int, manga: Manga, is_read: Optional[bool] = None, reset: bool = False,
                 is_favorite: Optional[bool] = None, is_queued: Optional[bool] = None,
                 rating=UNCHANGED) -> UserMangaData:
    """Changes read, favorite and queue flags and the rating. A None flag is left as it is;
    rating=None clears the rating. Marking the manga read or unread does the same to every chapter."""
    user_data: UserMangaData = db.UserMangaData.getOrCreate(user_id, manga)
    db.session.begin_nested()
    if user_data.new:
        db.session.add(user_data)

    if is_read is not None:
        user_data.is_read = is_read
        _mark_chapters(user_id, manga.id, [chapter.number for chapter in manga.chapters], is_read)
    if reset:
        user_data.current_chapter = 1
        user_data.current_page = 1
        _mark_chapters(user_id, manga.id, [chapter.number for chapter in manga.chapters], False)
    if rating is not UNCHANGED:
        user_data.rating = rating
    if is_favorite is not None:
        user_data.is_favorite = is_favorite
        user_data.favorited_when = db.getDatetimeISONow() if is_favorite else ""
    if is_queued is not None:
        user_data.is_queued = is_queued
        user_data.queued_when = db.getDatetimeISONow() if is_queued else ""

    db.session.commit()
    return user_data

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import ForeignKey, ForeignKeyConstraint, Index
from sqlalchemy.orm import DeclarativeBase, MappedAsDataclass, mapped_column, Mapped, mapped_column, relationship

from datetime import datetime, timezone

from typing import Optional, Annotated, List

import os, re
from .enum import Access
from .helpers import is_video

int_pk = Annotated[int, mapped_column(primary_key=True)]
str_pk = Annotated[str, mapped_column(primary_key=True)]
unique_str = Annotated[str, mapped_column(unique=True)]
manga_id_fk = Annotated[int, mapped_column(ForeignKey("manga.id"))]

class BaseModel(DeclarativeBase):
    def __getitem__(self, key):
        return getattr(self, key)

db_engine = SQLAlchemy(model_class=BaseModel)

# Dataclass behaviour is added here rather than on BaseModel. Flask-SQLAlchemy copies
# BaseModel into a new class, and SQLAlchemy 2.1+ rejects copying a class that is already a dataclass.
class Model(MappedAsDataclass, db_engine.Model):
    __abstract__ = True

class Path(Model):
    path: Mapped[str_pk]

    def sortList(path_list: list[str], isDirs=False):
        if isDirs:
            path_list.sort(key=lambda path: Path.alphanum_key(str.casefold(path)))
        else:
            path_list.sort(key=lambda path: Path.alphanum_key(os.path.splitext(str.casefold(path))[0]))

    convert = lambda text: int(text) if text.isdigit() else text.lower()
    alphanum_key = lambda key: [Path.convert(c) for c in re.split('([0-9]+)', str.casefold(key))]

# Username, passwords, preferences
class User(Model):
    __tablename__ = "user"
    id:Mapped[int_pk] = mapped_column(unique=True, init=False)
    username: Mapped[unique_str]
    password: Mapped[str]

    approved: Mapped[bool] = mapped_column(default=False)
    role: Mapped[str] = mapped_column(default=Access.USER.toString())
    date_created: Mapped[str] = mapped_column(default=None)
    email: Mapped[Optional[str]] = mapped_column(default=None)
    # Set by an admin, or at login when the stored name breaks the username rules. Until the user picks a
    # new name, the server only lets them change it or log out. Nullable so older databases get the column.
    must_change_username: Mapped[Optional[bool]] = mapped_column(default=False, nullable=True)
    # The user whose invite this account joined with. Not a foreign key: the inviter's account can be deleted.
    invited_by: Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    # "ltr" or "rtl" for every series, on every device. None: never chosen, which reads left to right.
    reading_direction: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)

    def __repr__(self):
        return f'<Name {self.username}>  ID {self.id} ({self.email}) Created "{self.date_created}" <approved: {self.approved}>'
    
    def create(username: str, password_hash: str) -> "User":
        user = User(username=username, password=password_hash, date_created=str(datetime.now(timezone.utc)))
        return user

    def toJson(self):
        role = Access.fromString(self.role)
        return {
            "id": self.id,
            "username": self.username,
            "role": str(role),
            "approved": self.approved,
            "is_owner": role == Access.OWNER,
            "is_admin": role >= Access.ADMIN,
            "is_mod": role >= Access.MODERATOR,
            "must_change_username": bool(self.must_change_username),
            "reading_direction": self.reading_direction,
        }

# Settings changed from the web interface. They override config.toml, which only sets the starting values.
class ServerSetting(Model):
    __tablename__ = "server_setting"
    key: Mapped[str_pk]
    value: Mapped[str]

# Login tokens for apps that can't use the browser cookie (mobile app, separate web client).
# Only a hash is stored, so a leaked database can't be used to log in.
class ApiToken(Model):
    __tablename__ = "api_token"
    id: Mapped[int_pk] = mapped_column(init=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    token_hash: Mapped[str] = mapped_column(unique=True, index=True)
    name: Mapped[str] = mapped_column(default="")
    created: Mapped[Optional[str]] = mapped_column(default=None)
    last_used: Mapped[Optional[str]] = mapped_column(default=None)

    def toJson(self):
        return {
            "id": self.id,
            "name": self.name,
            "created": self.created,
            "last_used": self.last_used,
        }

# Invite codes, shared as a link or QR code. Only a hash is stored, like ApiToken.
# What an invite allows depends on its creator's role when it's used (see server/invites.py).
class Invite(Model):
    __tablename__ = "invite"
    id: Mapped[int_pk] = mapped_column(init=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    code_hash: Mapped[str] = mapped_column(unique=True, index=True)
    created: Mapped[str]
    expires: Mapped[str]
    # None means it can be used any number of times until it expires. No column default: it would replace None.
    max_uses: Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    uses: Mapped[int] = mapped_column(default=0)

class UserMangaData(Model):
    user_id:Mapped[int_pk] = mapped_column(ForeignKey("user.id"))
    manga_id:Mapped[manga_id_fk] = mapped_column(primary_key=True)

    current_chapter:Mapped[int] = mapped_column(default=1)
    current_page:Mapped[int] = mapped_column(default=1)
    is_read:Mapped[bool] = mapped_column(default=False)
    is_favorite:Mapped[bool] = mapped_column(default=False)
    is_queued:Mapped[bool] = mapped_column(default=False)
    favorited_when:Mapped[Optional[str]] = mapped_column(default=None)
    queued_when:Mapped[Optional[str]] = mapped_column(default=None)
    last_seen:Mapped[Optional[str]] = mapped_column(default=None)
    # The user's score from 1 to 10, or None when they haven't rated it
    rating:Mapped[Optional[int]] = mapped_column(default=None, nullable=True)

    manga:Mapped["Manga"] = relationship(default=None, viewonly=True)

    new:bool = False

    def toJson(self):
        return {
            "user_id": self.user_id,
            "manga_id": self.manga_id,
            "current_chapter": self.current_chapter,
            "current_page": self.current_page,
            "is_read": self.is_read,
            "is_favorite": self.is_favorite,
            "is_queued": self.is_queued,
            "favorited_when": self.favorited_when,
            "queued_when": self.queued_when,
            "last_seen": self.last_seen,
            "rating": self.rating,
        }
 
    def __repr__(self):
        return f"<UserMangaData({self.user_id=}, {self.manga_id=}, {self.current_chapter=}, {self.current_page=}, {self.is_read=}, {self.is_favorite=}, {self.last_seen=})>"


# Which chapters a user has read. Keyed by chapter number, like the saved position in UserMangaData.
class UserChapterData(Model):
    __tablename__ = "user_chapter_data"
    user_id:Mapped[int_pk] = mapped_column(ForeignKey("user.id"))
    manga_id:Mapped[int_pk] = mapped_column(ForeignKey("manga.id"))
    chapter_number:Mapped[int_pk]
    is_read:Mapped[bool] = mapped_column(default=False)
    read_when:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)


class ContentTag(Model):
    __tablename__ = "content_tag"
    tag:Mapped[str_pk] = mapped_column(unique=True)
    nsfw:Mapped[bool] = mapped_column(default=False)
    mangas:Mapped[List["MangaMetadata"]] = relationship(default_factory=list, secondary="manga_content_tag", back_populates="tags")

    def __repr__(self):
        return f"<Tag({self.tag=}, {self.nsfw=})>"
    
    def toJson(self):
        return {
            "tag": self.tag,
            "nsfw": self.nsfw,
        }

class MangaContentTag(Model):
    __tablename__ = "manga_content_tag"
    manga_id:Mapped[int_pk] = mapped_column(ForeignKey("manga_metadata.manga_id"))
    tag:Mapped[str_pk] = mapped_column(ForeignKey("content_tag.tag"))

class MangaMetadata(Model):
    __tablename__ = "manga_metadata"
    manga_id:Mapped[manga_id_fk] = mapped_column(init=False, primary_key=True)

    tags:Mapped[List["ContentTag"]] = relationship(default_factory=list, secondary="manga_content_tag", back_populates="mangas")
    language:Mapped[Optional[str]] = mapped_column(default="")

    # Series details, from ComicInfo.xml or approved edits (server/metadata.py)
    summary:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    writer:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    artist:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    publisher:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    genres:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)  # comma separated
    age_rating:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    web:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    reading_direction:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)  # "ltr" or "rtl"
    format:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)  # e.g. "Webtoon"
    year:Mapped[Optional[int]] = mapped_column(default=None, nullable=True)  # overrides the year in file names
    # None: files not checked yet. "none": checked, nothing found. "file": read from ComicInfo.xml. "edited": changed on the server.
    metadata_source:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)

    def toJson(self):
        return {
            "manga_id": self.manga_id,
            "language": self.language,
            "tags": [tag.toJson() for tag in self.tags],
        }

    def __repr__(self):
        return f"<Metadata({self.manga_id=}, {self.language=}, {self.tags=})>"

# A change to a series' details proposed by a user. Admins approve or reject it.
class MetadataSuggestion(Model):
    __tablename__ = "metadata_suggestion"
    id:Mapped[int_pk] = mapped_column(init=False)
    manga_id:Mapped[int] = mapped_column(ForeignKey("manga.id"), index=True)
    user_id:Mapped[int] = mapped_column(ForeignKey("user.id"))
    changes:Mapped[str]  # JSON object of field: new value
    status:Mapped[str] = mapped_column(default="pending", index=True)  # pending, approved, rejected
    created:Mapped[Optional[str]] = mapped_column(default=None)
    reviewed_by:Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    reviewed_when:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)

# A bug report, idea or content request sent from the app (server/feedback.py). The owner (and, for
# content, admins) reviews it. FeedbackEvent holds its timeline, which a future agent worker also posts to.
class Feedback(Model):
    __tablename__ = "feedback"
    id: Mapped[int_pk] = mapped_column(init=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id"), index=True)
    kind: Mapped[str]  # bug, app_idea, server_idea, content_request, content_problem
    title: Mapped[str]
    body: Mapped[str] = mapped_column(default="")
    status: Mapped[str] = mapped_column(default="new", index=True)
    steps: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    expected: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    actual: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    # Not foreign keys: the series can be deleted and rescanned under a new id
    manga_id: Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    manga_title: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    chapter: Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    context: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)  # JSON: versions, platform, route
    client_log: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    server_log: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    created: Mapped[Optional[str]] = mapped_column(default=None, index=True)
    updated: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    # Set when the agent worker (not built yet) claims an item, so two workers don't triage it at once
    claimed_when: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)

class FeedbackAttachment(Model):
    __tablename__ = "feedback_attachment"
    id: Mapped[int_pk] = mapped_column(init=False)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"), index=True)
    file_name: Mapped[str]  # random name in <FEEDBACK_PATH>/<feedback_id>/
    content_type: Mapped[str]
    size: Mapped[int]
    created: Mapped[Optional[str]] = mapped_column(default=None)

class FeedbackEvent(Model):
    __tablename__ = "feedback_event"
    id: Mapped[int_pk] = mapped_column(init=False)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("feedback.id"), index=True)
    author: Mapped[str]  # user, staff, agent, system
    kind: Mapped[str]  # comment, status, triage, plan, plan_decision
    body: Mapped[str] = mapped_column(default="")
    user_id: Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    data: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)  # JSON, e.g. {"from": "new", "to": "done"}
    created: Mapped[Optional[str]] = mapped_column(default=None)

# An old page image a crunch packed into `archive` but couldn't delete (e.g. a file in use on Windows).
# The scanner leaves `folder` out while rows point at it, so the images don't come back as a chapter.
class PendingDeletion(Model):
    __tablename__ = "pending_deletion"
    id: Mapped[int_pk] = mapped_column(init=False)
    path: Mapped[str] = mapped_column(unique=True)
    folder: Mapped[str] = mapped_column(index=True)
    archive: Mapped[str]
    remove_folder: Mapped[bool]  # Remove the folder once it's empty (not for a manga's own folder)
    manga_title: Mapped[str] = mapped_column(default="")
    error: Mapped[str] = mapped_column(default="")
    created: Mapped[Optional[str]] = mapped_column(default=None)

    def toJson(self):
        return {"id": self.id, "path": self.path, "manga_title": self.manga_title,
                "error": self.error, "created": self.created}

class Manga(Model):
    __tablename__ = "manga"
    id:Mapped[int_pk] = mapped_column(init=False, unique=True)
    title:Mapped[str]
    original_title:Mapped[str]
    path: Mapped[str] = mapped_column(index=True)  # Scans look series up by their folder

    manga_metadata:Mapped["MangaMetadata"] = relationship(cascade="all, delete-orphan")

    chapters:Mapped[List["Chapter"]] = relationship(default_factory=list, back_populates="manga", cascade="all, delete-orphan")

    date_uploaded:Mapped[str] = mapped_column(default=None)
    # Unused, always "". Kept because older versions still write it, so dropping it would break a rollback.
    relative_path:Mapped[str] = mapped_column(default="")
    # Earliest year found in the file names, e.g. "v01 (2019)". None when the names have no year.
    release_year:Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    # When chapters were last added. None for manga scanned before this was tracked, which use date_uploaded.
    last_updated:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    # Minutes between scheduled checks of this series for new chapters, on top of the library's schedule.
    # None: only the library's schedule (server/scan_schedule.py).
    scan_interval:Mapped[Optional[int]] = mapped_column(default=None, nullable=True)
    # When the schedule last checked this series on its own (ISO time)
    last_scanned:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)
    # The cover an admin chose (JSON, server/covers.py). None: the first image page (or a video frame).
    cover:Mapped[Optional[str]] = mapped_column(default=None, nullable=True)

    new = False
    
    def toJson(self):
        return {
            "id": self.id,
            "title": self.title,
            "original_title": self.original_title,
            "total_chapters": len(self.chapters),
            "manga_metadata": self.manga_metadata.toJson(),
            "date_uploaded": self.date_uploaded,
            "release_year": self.release_year,
            "last_updated": self.last_updated or self.date_uploaded,
        }

class Chapter(Model):
    __tablename__ = "chapter"
    manga_id:Mapped[manga_id_fk] = mapped_column(init=False, primary_key=True)
    number:Mapped[int_pk]
    path: Mapped[str]
    archive_type: Mapped[Optional[str]] = mapped_column(default=None, nullable=True)

    title:Mapped[Optional[str]] = mapped_column(default="")
    manga:Mapped["Manga"] = relationship(default=None, back_populates="chapters")

    pages:Mapped[List["Page"]] = relationship(default_factory=list, cascade="all, delete-orphan", back_populates="chapter")

    def is_archive(self):
        return self.archive_type is not None 

    def __repr__(self):
        return f"<Chapter({self.manga_id=}, {self.title=}, {self.number=}, {self.pages=})"
    
    def toJson(self):
        return {
            'manga_id': self.manga_id,
            'title': self.title,
            'number': self.number,
            'page_count': len(self.pages),
        }
    
class Page(Model):
    __tablename__ = "page"
    number:Mapped[int_pk]
    manga_id:Mapped[int_pk] = mapped_column(init=False)
    chapter_number:Mapped[int_pk] = mapped_column(init=False)
    file_name: Mapped[str]

    manga:Mapped["Manga"] = relationship("Manga", foreign_keys=[manga_id], default=None, viewonly=True)
    chapter:Mapped["Chapter"] = relationship(foreign_keys=[manga_id, chapter_number], default=None, viewonly=True)

    __table_args__ = (
        ForeignKeyConstraint(
            [manga_id], ["manga.id"]
        ),
        ForeignKeyConstraint(
            [manga_id, chapter_number], ["chapter.manga_id", "chapter.number"]
        ),
        # The primary key starts with the page number, so it can't find a chapter's pages. Without this,
        # every page lookup reads the whole table.
        Index("ix_page_chapter", "manga_id", "chapter_number"),
    )

    def __repr__(self):
        return f"<Page({self.number=}, {self.file_name=}, {self.manga_id=}, {self.chapter_number=})>"

    def is_video(self) -> bool:
        return is_video(self.file_name)
    
    def toJson(self):
        return {
            "number": self.number,
            "file_name": self.file_name,
            "manga_id": self.manga_id,
            "chapter_number": self.chapter_number,
            "is_video": self.is_video(),

            "manga": self.manga.id,
            "chapter": self.chapter.number,
        }
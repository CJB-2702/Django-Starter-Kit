"""EventContext — full context for an Event. Inherits ActivityThreadContext."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.events.control_layer.activity_thread_context import ActivityThreadContext

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractUser
    from django.core.files.uploadedfile import UploadedFile
    from app.events.models import Comment, Event
    from app.events.control_layer.activity_thread_context import ActivityThreadStruct
    from app.events.control_layer.handlers.event_handler import EventResult
    from app.events.control_layer.handlers.file_handler import FileResult


@dataclass
class EventDetailStruct:
    """
    Fully assembled event view returned by EventContext.load().
    Templates and entrypoints only ever import EventContext and EventDetailStruct —
    ActivityThread and ActivityThreadStruct are implementation details.
    """
    event:                "Event"
    comment_structs:      list
    unlinked_attachments: list
    can_comment:          bool
    detail:               "dict | None"


class EventContext(ActivityThreadContext):
    """
    Full context for an Event. Inherits all thread operations from ActivityThreadContext.
    event_id == thread_id because Event IS-A ActivityThread via Django MTI —
    the same integer PK identifies both the event row and its activity_thread parent row.
    """

    def __init__(self, event_id: int, actor: "AbstractUser | None" = None) -> None:
        super().__init__(thread_id=event_id, actor=actor)
        self._event: "Event | None" = None

    # ------------------------------------------------------------------ #
    # Lazy state
    # ------------------------------------------------------------------ #

    @property
    def event(self) -> "Event":
        if self._event is None:
            from app.events.models import Event
            self._event = Event.objects.select_related("domain", "created_by").get(
                pk=self._thread_id
            )
        return self._event

    # ------------------------------------------------------------------ #
    # Reads — override to return EventDetailStruct
    # ------------------------------------------------------------------ #

    def load(self, include_shadow: bool = False) -> EventDetailStruct:
        """
        Returns EventDetailStruct combining thread data with event fields.
        Callers receive a single struct — no knowledge of ActivityThread required.
        """
        thread_struct = super().load(include_shadow=include_shadow)
        return EventDetailStruct(
            event=self.event,
            comment_structs=thread_struct.comment_structs,
            unlinked_attachments=thread_struct.unlinked_attachments,
            can_comment=thread_struct.allow_comments,
            detail=self._load_detail(),
        )

    # ------------------------------------------------------------------ #
    # Event writes
    # ------------------------------------------------------------------ #

    def edit(self, post_data) -> "EventResult":
        """Delegates field editing and diff tracking to EventHandler."""
        from app.events.control_layer.handlers.event_handler import EventHandler
        return EventHandler(self.actor).edit(self.event, post_data)

    def delete(self) -> None:
        """Soft-delete the event. Thread row and comments remain for audit trail."""
        self.event._soft_delete(self.actor)

    # ------------------------------------------------------------------ #
    # Guards — override inherited thread writes with event-level checks
    # ------------------------------------------------------------------ #

    def add_comment(self, content: str, is_human_made: bool = True) -> "Comment":
        if self.event.deleted_at is not None:
            raise ValueError("Cannot add a comment to a deleted event.")
        return super().add_comment(content, is_human_made)

    def upload_file(
        self,
        uploaded_file: "UploadedFile",
        comment: "Comment | None" = None,
    ) -> "FileResult":
        if self.event.deleted_at is not None:
            raise ValueError("Cannot upload files to a deleted event.")
        return super().upload_file(uploaded_file, comment)

    # ------------------------------------------------------------------ #
    # Private
    # ------------------------------------------------------------------ #

    def _load_detail(self) -> "dict | None":
        return None

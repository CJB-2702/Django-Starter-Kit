"""CommentHandler — add comments with atomic file upload."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from django.db import transaction

from app.events.models import Attachment, Comment, Event

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractUser


@dataclass
class CommentResult:
    ok:      bool
    comment: "Comment | None" = None
    errors:  list[str] = field(default_factory=list)


class CommentHandler:
    """
    Handles add operations on Comment rows.
    Edit and delete are owned by ActivityThreadContext (and its EventContext subclass).
    """

    def __init__(self, actor: "AbstractUser") -> None:
        self.actor = actor

    def add(self, event: "Event", post_data, files=None) -> CommentResult:
        """Create a comment and optionally upload a file in one transaction."""
        content = post_data.get("content", "").strip()
        if not content:
            return CommentResult(ok=False, errors=["Comment content is required."])

        uploaded_file = files.get("file") if files else None
        if uploaded_file and not getattr(uploaded_file, "name", None):
            uploaded_file = None

        with transaction.atomic():
            comment = Comment.objects.create(
                activity_thread_id=event.pk,
                content=content,
                is_human_made=True,
                revision=1,
                created_by=self.actor,
                updated_by=self.actor,
            )

            if uploaded_file:
                from app.events.control_layer.handlers.file_handler import FileHandler
                result = FileHandler(self.actor).upload(comment, uploaded_file)
                if not result.ok:
                    transaction.set_rollback(True)
                    return CommentResult(ok=False, errors=result.errors)

        return CommentResult(ok=True, comment=comment)

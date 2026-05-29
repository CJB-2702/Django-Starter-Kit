"""CommentContext — stateful control object for a single Comment."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.events.control_layer.domain_structs.comment_struct import CommentStruct

if TYPE_CHECKING:
    from app.events.models import Attachment, Comment, Event


class CommentContext:
    """
    Thin wrapper around CommentStruct providing the delete operation.
    Delete demotes Attachment rows to thread-level (SET_NULL) instead of cascading —
    files are never orphaned or deleted via this path.
    """

    def __init__(self, comment_id: int, actor) -> None:
        self.struct = CommentStruct(comment_id)
        self.actor  = actor
        self._event = None

    @classmethod
    def create_from_struct(cls, comment_struct: CommentStruct, actor) -> "CommentContext":
        """Build from a pre-loaded struct. Issues no DB queries."""
        instance = cls.__new__(cls)
        instance.struct = comment_struct
        instance.actor  = actor
        instance._event = None
        return instance

    @property
    def event(self):
        if self._event is None:
            from app.events.models import Event
            self._event = Event.objects.select_related("domain").get(
                pk=self.struct.comment.activity_thread_id
            )
        return self._event

    def delete(self) -> None:
        """
        Demote this comment's active Attachment rows to thread-level (SET_NULL),
        then soft-delete the Comment. File rows are preserved.
        """
        from app.events.models import Attachment
        from django.db import transaction
        from django.utils import timezone

        with transaction.atomic():
            now = timezone.now()
            Attachment.objects.filter(
                comment=self.struct.comment, deleted_at__isnull=True
            ).update(comment=None, updated_at=now, updated_by=self.actor)
            self.struct.comment._soft_delete(self.actor)

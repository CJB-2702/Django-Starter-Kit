"""ActivityThreadContext — base context for any ActivityThread."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from app.events.models.attachment import AttachmentType

if TYPE_CHECKING:
    from django.contrib.auth.models import AbstractUser
    from django.core.files.uploadedfile import UploadedFile
    from app.events.models import ActivityThread, Attachment, Comment, File
    from app.events.control_layer.domain_structs.comment_struct import CommentStruct
    from app.events.control_layer.handlers.file_handler import FileResult
    from app.events.control_layer.handlers.comment_handler import CommentResult


@dataclass
class ActivityThreadStruct:
    thread:                  "ActivityThread"
    thread_type:             str
    allow_comments:          bool
    allow_direct_attachments: bool
    comment_structs:         "list[CommentStruct]"
    unlinked_attachments:    "list[Attachment]"


class ActivityThreadContext:
    """
    Context for a single ActivityThread. Owns all reads and writes for that thread.
    Use directly for asset threads (photo_gallery, documentation).
    Subclass for entity-specific behaviour — see EventContext.
    """

    def __init__(self, thread_id: int, actor: "AbstractUser | None" = None) -> None:
        self._thread_id = thread_id
        self.actor = actor
        self._thread: "ActivityThread | None" = None

    # ------------------------------------------------------------------ #
    # Lazy state
    # ------------------------------------------------------------------ #

    @property
    def thread(self) -> "ActivityThread":
        if self._thread is None:
            from app.events.models import ActivityThread
            self._thread = ActivityThread.objects.get(pk=self._thread_id)
        return self._thread

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    def load(self, include_shadow: bool = False) -> ActivityThreadStruct:
        """
        3 queries: thread row, all comments, all attachments.
        Partitions attachments in memory; builds CommentStructs via from_components().
        """
        from app.events.models import ActivityThread, Comment, Attachment
        from app.events.control_layer.domain_structs.comment_struct import CommentStruct

        thread = ActivityThread.objects.get(pk=self._thread_id)
        self._thread = thread

        comment_qs = Comment.objects.filter(
            activity_thread_id=self._thread_id,
            deleted_at__isnull=True,
        ).select_related("created_by")
        if not include_shadow:
            comment_qs = comment_qs.filter(is_human_made=True)
        comments = list(comment_qs.order_by("created_at"))

        attachments = list(
            Attachment.objects.filter(
                thread_id=self._thread_id,
                deleted_at__isnull=True,
            ).select_related("file").order_by("display_order", "created_at")
        )

        comment_id_set = {c.pk for c in comments}
        atts_by_comment: dict[int, list] = defaultdict(list)
        unlinked: list = []
        for att in attachments:
            if att.comment_id is not None and att.comment_id in comment_id_set:
                atts_by_comment[att.comment_id].append(att)
            elif att.comment_id is None:
                unlinked.append(att)

        comment_structs = [
            CommentStruct.from_components(
                c,
                atts_by_comment.get(c.pk, []),
                [a.file for a in atts_by_comment.get(c.pk, [])],
            )
            for c in comments
        ]

        return ActivityThreadStruct(
            thread=thread,
            thread_type=thread.thread_type,
            allow_comments=thread.allow_comments,
            allow_direct_attachments=thread.allow_direct_attachments,
            comment_structs=comment_structs,
            unlinked_attachments=unlinked,
        )

    # ------------------------------------------------------------------ #
    # Comment writes
    # ------------------------------------------------------------------ #

    def add_comment(self, content: str, is_human_made: bool = True) -> "Comment":
        """Add a human or machine comment. Raises ValueError if allow_comments=False."""
        from app.events.models import Comment

        if not self.thread.allow_comments:
            raise ValueError("This thread does not allow comments.")
        return Comment.objects.create(
            activity_thread_id=self._thread_id,
            content=content,
            is_human_made=is_human_made,
            revision=1,
            created_by=self.actor,
            updated_by=self.actor,
        )

    def add_machine_comment(self, content: str) -> "Comment":
        """Visible machine comment (status change, notable transition). deleted_at=None."""
        from app.events.models import Comment

        return Comment.objects.create(
            activity_thread_id=self._thread_id,
            content=content,
            is_human_made=False,
            deleted_at=None,
            revision=1,
            created_by=self.actor,
            updated_by=self.actor,
        )

    def add_shadow_comment(self, diff_payload: str) -> "Comment":
        """Invisible diff record. deleted_at set at creation."""
        from app.events.models import Comment

        now = timezone.now()
        return Comment.objects.create(
            activity_thread_id=self._thread_id,
            content=diff_payload,
            is_human_made=False,
            deleted_at=now,
            created_by=self.actor,
            updated_by=self.actor,
        )

    def edit_comment(self, old_comment: "Comment", post_data, files=None) -> "CommentResult":
        """
        Immutable revision pattern:
          1. Demote old comment's Attachment rows to thread-level (SET_NULL comment_id).
          2. Soft-delete old Comment.
          3. Create new Comment (revision + 1) on same activity_thread.
          4. Re-create Attachment rows for carried-forward files pointing to new comment.
          5. Optionally upload a newly attached file.
        """
        from app.events.models import Comment, Attachment
        from app.events.control_layer.handlers.comment_handler import CommentResult

        content = post_data.get("content", "").strip()
        if not content:
            return CommentResult(ok=False, errors=["Comment content cannot be blank."])

        with transaction.atomic():
            now = timezone.now()

            Attachment.objects.filter(
                comment=old_comment, deleted_at__isnull=True
            ).update(comment=None, updated_at=now, updated_by=self.actor)

            old_comment.deleted_at = now
            old_comment.updated_by = self.actor
            old_comment.save(update_fields=["deleted_at", "updated_by", "updated_at"])

            new_comment = Comment.objects.create(
                activity_thread_id=self._thread_id,
                content=content,
                is_human_made=True,
                origin_id=old_comment,
                revision=old_comment.revision + 1,
                created_by=self.actor,
                updated_by=self.actor,
            )

            for att in Attachment.objects.filter(comment=old_comment):
                Attachment.objects.create(
                    thread_id=self._thread_id,
                    comment=new_comment,
                    file=att.file,
                    attachment_type=att.attachment_type,
                    caption=att.caption,
                    display_order=att.display_order,
                    created_by=self.actor,
                    updated_by=self.actor,
                )

            if files:
                uploaded_file = files.get("file")
                if uploaded_file and getattr(uploaded_file, "name", None):
                    file_result = self.upload_file(uploaded_file, comment=new_comment)
                    if not file_result.ok:
                        transaction.set_rollback(True)
                        return CommentResult(ok=False, errors=file_result.errors)

        return CommentResult(ok=True, comment=new_comment)

    def delete_comment(self, comment: "Comment") -> None:
        """
        Demotes all active Attachment rows to thread-level (SET_NULL),
        then soft-deletes the comment. Files are preserved.
        """
        from app.events.models import Attachment

        with transaction.atomic():
            now = timezone.now()
            Attachment.objects.filter(
                comment=comment, deleted_at__isnull=True
            ).update(comment=None, updated_at=now, updated_by=self.actor)
            comment._soft_delete(self.actor)

    # ------------------------------------------------------------------ #
    # File + attachment writes
    # ------------------------------------------------------------------ #

    def upload_file(
        self,
        uploaded_file: "UploadedFile",
        comment: "Comment | None" = None,
    ) -> "FileResult":
        """
        Validate → create File → create Attachment(thread=self.thread, comment=comment).
        If comment is None (direct-to-thread upload), raises if allow_direct_attachments=False.
        Cross-thread integrity check fires if comment is supplied.
        """
        from app.events.models import File, Attachment
        from app.events.control_layer.handlers.file_handler import FileResult
        from app.events.models.file import ALLOWED_EXTENSIONS, MAX_FILE_SIZE_BYTES
        from pathlib import Path

        if comment is None and not self.thread.allow_direct_attachments:
            raise ValueError("This thread does not allow direct file attachments.")

        if comment is not None and comment.activity_thread_id != self._thread_id:
            raise ValueError("Comment does not belong to this thread.")

        if not uploaded_file or not getattr(uploaded_file, "name", None):
            return FileResult(ok=False, errors=["No file provided."])

        errors = self._validate_file(uploaded_file)
        if errors:
            return FileResult(ok=False, errors=errors)

        with transaction.atomic():
            file_obj = File.objects.create(
                file=uploaded_file,
                original_filename=uploaded_file.name,
                file_size=uploaded_file.size,
                mime_type=uploaded_file.content_type or "",
                created_by=self.actor,
                updated_by=self.actor,
            )

            ext = Path(uploaded_file.name).suffix.lower()
            att_type = (
                AttachmentType.IMAGE
                if ext in ALLOWED_EXTENSIONS.get("images", set())
                else AttachmentType.DOCUMENT
            )

            existing_count = Attachment.objects.filter(
                thread_id=self._thread_id,
                comment=comment,
                deleted_at__isnull=True,
            ).count()

            Attachment.objects.create(
                thread_id=self._thread_id,
                comment=comment,
                file=file_obj,
                attachment_type=att_type,
                display_order=existing_count,
                created_by=self.actor,
                updated_by=self.actor,
            )

        return FileResult(ok=True, file=file_obj)

    def attach_file(
        self,
        file: "File",
        comment: "Comment | None" = None,
        attachment_type: str = AttachmentType.DOCUMENT,
        caption: str = "",
        display_order: int = 0,
    ) -> "Attachment":
        """
        Create an Attachment row linking an already-uploaded File to this thread.
        Invariant: if comment is given, comment.activity_thread_id must equal self._thread_id.
        """
        from app.events.models import Attachment

        if comment is not None and comment.activity_thread_id != self._thread_id:
            raise ValueError(
                "Comment does not belong to this thread. "
                "Cross-thread attachment is not permitted."
            )
        return Attachment.objects.create(
            thread_id=self._thread_id,
            comment=comment,
            file=file,
            attachment_type=attachment_type,
            caption=caption,
            display_order=display_order,
            created_by=self.actor,
            updated_by=self.actor,
        )

    # ------------------------------------------------------------------ #
    # Private
    # ------------------------------------------------------------------ #

    def _validate_file(self, uploaded_file: "UploadedFile") -> list[str]:
        from app.events.models import File
        from app.events.models.file import MAX_FILE_SIZE_BYTES
        from pathlib import Path

        errors: list[str] = []
        name = getattr(uploaded_file, "name", None) or ""
        if not name:
            return ["File has no name."]
        if uploaded_file.size > MAX_FILE_SIZE_BYTES:
            errors.append("File exceeds maximum size of 100 MB.")
        if not File.is_allowed_extension(name):
            ext = Path(name).suffix.lower()
            errors.append(f"File type '{ext}' is not allowed.")
        return errors

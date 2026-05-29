"""File preview utilities — read-only, presentation layer only."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.events.models import File
    from app.events.control_layer.event_context import EventDetailStruct


def get_text_snippet(file_obj: "File", max_chars: int = 50) -> str:
    try:
        with file_obj.file.open("r") as fh:
            return fh.read(max_chars)
    except Exception:
        return ""


def build_comments_context(struct: "EventDetailStruct") -> list[dict]:
    """
    Process an EventDetailStruct into a flat list for template rendering.
    Each entry: {comment, comment_hash, attachments: [{attachment, snippet}]}
    """
    from app.utils.hashids import encode_id

    result = []
    for comment_struct in struct.comment_structs:
        att_data = []
        for att in comment_struct.attachments:
            if att.file.deleted_at is not None:
                continue
            snippet = get_text_snippet(att.file) if att.file.is_text_preview() else None
            att_data.append({"attachment": att, "snippet": snippet})
        result.append({
            "comment":      comment_struct.comment,
            "comment_hash": encode_id(comment_struct.comment.pk),
            "attachments":  att_data,
        })
    return result

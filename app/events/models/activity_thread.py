from __future__ import annotations

from django.db import models

from app.administration.models.auditable_mixin import AuditFieldsMixin


class ActivityThreadType(models.TextChoices):
    EVENT         = "event",         "Event Thread"
    PHOTO_GALLERY = "photo_gallery", "Photo Gallery"
    DOCUMENTATION = "documentation", "Documentation"


class ActivityThread(AuditFieldsMixin):
    thread_type              = models.CharField(max_length=50, choices=ActivityThreadType.choices)
    allow_comments           = models.BooleanField(default=True)
    allow_direct_attachments = models.BooleanField(default=True)

    class Meta:
        db_table = "activity_thread"

    def __str__(self) -> str:
        return f"ActivityThread #{self.pk} ({self.thread_type})"

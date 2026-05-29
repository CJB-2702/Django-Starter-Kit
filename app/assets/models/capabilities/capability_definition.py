from django.db import models

from app.administration.models.auditable_mixin import AuditFieldsMixin


class CapabilityDefinition(AuditFieldsMixin):
    """Catalog of capabilities that can be assigned to asset classes, models, and assets."""

    name        = models.CharField(max_length=200, unique=True)
    code        = models.CharField(max_length=50, unique=True)
    description = models.TextField(null=True, blank=True)
    is_active   = models.BooleanField(default=True)

    activity_thread = models.ForeignKey(
        "events.ActivityThread",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="capabilitydefinition_set",
    )

    class Meta:
        db_table = "capability_definition"
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

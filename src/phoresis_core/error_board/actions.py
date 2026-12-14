"""What the buttons of the errors page do: acknowledge occurrences, mark an error resolved, reopen it."""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from phoresis_core.models import ErrorLog, ErrorResolution

from .rows import group_rows

NOTE_LIMIT = 2000


def acknowledge(qs, user) -> int:
    return qs.filter(is_acknowledged=False).update(
        is_acknowledged=True, acknowledged_by_id=user.pk, acknowledged_at=timezone.now()
    )


def acknowledge_row(row_id: int | None, user) -> int:
    return acknowledge(ErrorLog.objects.filter(pk=row_id), user) if row_id else 0


def acknowledge_error(key: str, user) -> int:
    return acknowledge(group_rows(key), user)


@transaction.atomic
def resolve(key: str, user, note: str) -> ErrorResolution | None:
    """Mark one error resolved, and its occurrences acknowledged. None when it has no occurrence left."""
    rows = group_rows(key)
    if not rows.exists():
        return None
    resolution, _created = ErrorResolution.objects.update_or_create(
        error_key=key,
        defaults={"resolved_by": user, "resolved_at": timezone.now(), "note": note.strip()[:NOTE_LIMIT]},
    )
    acknowledge(rows, user)
    return resolution


def reopen(key: str) -> int:
    """Undo a resolution."""
    return ErrorResolution.objects.filter(error_key=key).delete()[0]

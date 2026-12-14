"""Template tags of the errors page (dashboard/templates/dashboard/errors.html, .erd- in errors.css)."""

from __future__ import annotations

import json

from django import template
from django.utils.html import format_html
from django.utils.timesince import timesince

register = template.Library()


@register.filter
def erd_ago(value) -> str:
    """ "3 hours ago": the largest unit only, where |timesince says "3 hours, 12 minutes"."""
    if not value:
        return ""
    return f"{timesince(value, depth=1)} ago"


@register.filter
def erd_json(value) -> str:
    """A stored JSON value, indented, for a <pre> (autoescaped like any text)."""
    try:
        return json.dumps(value, indent=2, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


_KIND = {
    "crash": ("500", "Crash: a user saw an error page"),
    "logged": ("E", "Logged error: no page broke"),
    "handled": ("H", "Handled: the page said what failed and went on"),
}

_STATUS = {
    "open": ("Open", "danger"),
    "came_back": ("Came back", "warn"),
    "resolved": ("Resolved", "muted"),
}

_SOURCE_ICON = {
    "http": ("bi-globe2", "HTTP request"),
    "celery": ("bi-gear", "Celery task"),
    "command": ("bi-terminal", "Management command"),
    "other": ("bi-question-circle", "Other / unknown"),
}


@register.simple_tag
def erd_kind(kind):
    """The 500 / E / H badge of a row or an error."""
    kind = kind if kind in _KIND else "logged"
    label, title = _KIND[kind]
    return format_html('<span class="erd-kind erd-kind--{}" title="{}">{}</span>', kind, title, label)


@register.simple_tag
def erd_status(status):
    label, tone = _STATUS.get(status, _STATUS["open"])
    return format_html('<span class="erd-pill erd-pill--{}">{}</span>', tone, label)


def _http_source(error) -> tuple[str, str]:
    identifier = error.view_name or error.view_func_name or "(unknown view)"
    return identifier, " ".join(part for part in (error.http_method, (error.request_path or "")[:120]) if part)


def _celery_source(error) -> tuple[str, str]:
    # Strip the module prefix: "gel_analyzer.tasks.detect_bands" -> "detect_bands"
    identifier = (error.task_name or "(unknown task)").split(".")[-1]
    detail = f"task_id={error.task_id[:24]}" if error.task_id else ""
    if detail and (error.retry_count or 0) > 0:
        detail += f" · retry {error.retry_count}"
    return identifier, detail


def _other_source(error) -> tuple[str, str]:
    return error.view_func_name or error.func_name or "", ""


_SOURCE_TEXT = {"http": _http_source, "celery": _celery_source}


@register.simple_tag
def erd_source(error):
    """The two-line "Source" of an occurrence: icon, app and view or task; then the request or the task id."""
    source_type = error.source_type if error.source_type in _SOURCE_ICON else "other"
    icon, title = _SOURCE_ICON[source_type]
    identifier, detail = _SOURCE_TEXT.get(source_type, _other_source)(error)
    return format_html(
        '<span class="erd-src" title="{}"><i class="bi {}" aria-hidden="true"></i><b>{}</b>{}</span>{}',
        title,
        icon,
        error.app_label or "—",
        format_html(' · <span class="erd-mono">{}</span>', identifier) if identifier else "",
        format_html('<span class="erd-sub erd-mono erd-cut">{}</span>', detail) if detail else "",
    )

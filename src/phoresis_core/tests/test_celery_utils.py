"""Tests for phoresis_core.celery_utils."""

import pytest

from phoresis_core.celery_utils import RobustTask, robust_task


def test_robust_task_decorator_returns_celery_task() -> None:
    @robust_task(soft_time_limit=10, time_limit=20)
    def my_task(self, x):
        return x * 2

    assert hasattr(my_task, "delay")
    assert hasattr(my_task, "apply_async")


def test_robust_task_uses_robust_task_base() -> None:
    @robust_task(soft_time_limit=10, time_limit=20)
    def my_task(self, x):
        return x

    assert isinstance(my_task, RobustTask) or issubclass(my_task.__class__, RobustTask)


@pytest.mark.django_db
def test_robust_task_runs_eagerly_in_test_mode(settings) -> None:
    # django_db marker required: RobustTask.after_return calls
    # close_old_connections(), which pytest-django blocks without DB access.
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True

    @robust_task(soft_time_limit=10, time_limit=20)
    def add(self, a, b):
        return a + b

    result = add.apply(args=(2, 3)).get()
    assert result == 5


@pytest.mark.django_db
def test_a_failed_task_is_logged_as_a_celery_error_with_its_own_signature() -> None:
    """Every failure is logged from RobustTask.__call__: the signature is what tells two of them apart."""
    from phoresis_core.models import ErrorLog

    @robust_task(soft_time_limit=10, time_limit=20, name="gel_analyzer.tasks.breaks_on_value")
    def breaks_on_value(self):
        raise ValueError("bad value")

    @robust_task(soft_time_limit=10, time_limit=20, name="gel_analyzer.tasks.breaks_on_key")
    def breaks_on_key(self):
        raise KeyError("missing")

    for task in (breaks_on_value, breaks_on_key):
        with pytest.raises((ValueError, KeyError)):
            task.apply().get()

    first, second = ErrorLog.objects.filter(task_name__startswith="gel_analyzer.tasks.breaks").order_by("id")
    assert (first.source_type, first.app_label, first.exception_type) == ("celery", "gel_analyzer", "ValueError")
    assert first.retry_count == 0
    assert first.error_signature and second.error_signature
    assert first.error_signature != second.error_signature

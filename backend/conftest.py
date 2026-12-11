import pytest

from apps.core import tasks as core_tasks
from apps.core.testing import api_as, logged, login, make_user  # noqa: F401  (pytest fixtures)


def pytest_configure(config):
    config.addinivalue_line("markers", "real_commit: keep transaction.on_commit deferral")
    config.addinivalue_line("markers", "asks: the expert must Accept a lead before check-in")


@pytest.fixture(autouse=True)
def _run_after_commit_at_once(request, monkeypatch):
    """Tests run inside one open transaction, so on_commit callbacks would never fire. Run them
    at once, except in tests that check the deferral itself (marker real_commit)."""
    if request.node.get_closest_marker("real_commit") is None:
        monkeypatch.setattr(core_tasks, "after_commit", lambda fn: fn())


@pytest.fixture(autouse=True)
def _leads_accept_themselves(request, monkeypatch):
    """Tests written before Accept / Deny check in straight after assigning: there the expert's
    Accept is taken as given. Tests of the answer itself (marker asks) see the real rule."""
    if request.node.get_closest_marker("asks") is not None:
        return
    from apps.bookings import lead_answers

    real = lead_answers.ask

    def ask_and_accept(b, why):
        real(b, why)
        b.accepted_at = b.asked_at

    monkeypatch.setattr(lead_answers, "ask", ask_and_accept)


@pytest.fixture(autouse=True)
def _fresh_cache():
    from django.core.cache import cache

    cache.clear()


@pytest.fixture(autouse=True)
def _fresh_level_cache():
    """Field levels of published versions are cached for the process (Q5.1); each test's database
    starts over, so the cache does too."""
    from apps.forms import access, rules

    access._published_levels.cache_clear()
    rules._published_spec.cache_clear()

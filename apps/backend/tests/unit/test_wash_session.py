from uuid import uuid4

from app.modules.wash_sessions.models import WashSession, WashSessionStatus


def session(**overrides: int) -> WashSession:
    values = {
        "payment_id": uuid4(),
        "user_id": uuid4(),
        "station_id": uuid4(),
        "tariff_version_id": uuid4(),
        "status": WashSessionStatus.CREATED,
        "initial_credit_minor": 1000,
        "top_up_credit_minor": 500,
        "consumed_amount_minor": 300,
        "remaining_credit_minor": 1200,
    }
    values.update(overrides)
    return WashSession(**values)


def test_session_balance_invariant() -> None:
    assert session().reconcile_balance()


def test_session_mismatch_requires_reconciliation() -> None:
    item = session(remaining_credit_minor=1199)
    assert not item.reconcile_balance()
    assert item.status == WashSessionStatus.RECONCILIATION_REQUIRED

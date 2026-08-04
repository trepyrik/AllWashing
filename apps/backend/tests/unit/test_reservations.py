from datetime import UTC, datetime, timedelta

from app.modules.reservations.models import StationReservation
from app.modules.reservations.service import ALLOWED_PAYMENT_AMOUNTS_MINOR, is_expired


def test_reservation_expiration_uses_utc_boundary() -> None:
    now = datetime.now(UTC)
    reservation = StationReservation(expires_at=now)

    assert is_expired(reservation, now=now)
    reservation.expires_at = now + timedelta(microseconds=1)
    assert not is_expired(reservation, now=now)


def test_reservation_exposes_integer_minor_unit_amounts() -> None:
    assert ALLOWED_PAYMENT_AMOUNTS_MINOR == [500, 1000, 1500, 2000]
    assert all(isinstance(amount, int) and amount > 0 for amount in ALLOWED_PAYMENT_AMOUNTS_MINOR)

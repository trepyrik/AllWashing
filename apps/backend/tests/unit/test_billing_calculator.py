import pytest

from app.modules.billing.calculator import BillingAccumulator


def test_accumulator_charges_exact_minute_without_rounding_loss() -> None:
    accumulator = BillingAccumulator()
    total = sum(accumulator.charge(rate_minor_per_minute=250, elapsed_ms=1000) for _ in range(60))
    assert total == 250
    assert accumulator.remainder == 0


def test_accumulator_preserves_fraction_between_program_intervals() -> None:
    accumulator = BillingAccumulator()
    first = accumulator.charge(rate_minor_per_minute=240, elapsed_ms=30_000)
    second = accumulator.charge(rate_minor_per_minute=180, elapsed_ms=45_000)
    assert first == 120
    assert second == 135


def test_accumulator_rejects_negative_values() -> None:
    with pytest.raises(ValueError):
        BillingAccumulator().charge(rate_minor_per_minute=-1, elapsed_ms=1000)

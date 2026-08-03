from dataclasses import dataclass


@dataclass(slots=True)
class BillingAccumulator:
    """Accumulates fractional minor currency units without losing rounding precision."""

    remainder: int = 0

    def charge(self, *, rate_minor_per_minute: int, elapsed_ms: int) -> int:
        if rate_minor_per_minute < 0:
            raise ValueError("rate_minor_per_minute must be non-negative")
        if elapsed_ms < 0:
            raise ValueError("elapsed_ms must be non-negative")
        self.remainder += rate_minor_per_minute * elapsed_ms
        charged_minor, self.remainder = divmod(self.remainder, 60_000)
        return charged_minor

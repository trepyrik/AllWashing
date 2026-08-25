class FakeSmsProvider:
    """Deterministic development adapter; deliberately emits no logs or network traffic."""

    async def send_verification_code(self, *, phone: str, code: str) -> None:
        del phone, code

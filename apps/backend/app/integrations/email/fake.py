class FakeEmailProvider:
    """Deterministic development adapter; codes come from configuration, never logs."""

    async def send_verification_email(self, *, email: str, code: str) -> None:
        del email, code

    async def send_password_reset_email(self, *, email: str, code: str) -> None:
        del email, code

    async def send_security_notification(self, *, email: str, message: str) -> None:
        del email, message

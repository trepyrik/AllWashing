from typing import Protocol


class SmsProvider(Protocol):
    async def send_verification_code(self, *, phone: str, code: str) -> None: ...

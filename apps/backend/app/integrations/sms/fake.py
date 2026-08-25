from app.integrations.sms.base import SmsDeliveryResult, SmsDeliveryStatus


class FakeSmsProvider:
    """Deterministic development adapter; deliberately emits no logs or network traffic."""

    provider_name = "fake"

    async def send_message(self, *, phone: str, message: str, request_id: str) -> SmsDeliveryResult:
        del phone, message
        return SmsDeliveryResult(
            provider=self.provider_name,
            message_id=f"fake:{request_id}",
            accepted=True,
            status=SmsDeliveryStatus.ACCEPTED,
            retryable=False,
        )

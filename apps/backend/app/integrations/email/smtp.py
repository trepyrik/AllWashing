import asyncio
import smtplib
from email.message import EmailMessage

from app.core.config import Settings


class SmtpEmailProvider:
    def __init__(self, settings: Settings) -> None:
        if not settings.smtp_host or not settings.smtp_from_email:
            raise RuntimeError("SMTP host and sender must be configured")
        self._settings = settings
        self._host = settings.smtp_host

    async def send_verification_email(self, *, email: str, code: str) -> None:
        await self._send(
            recipient=email,
            subject="Подтверждение email — AllWashing",
            body=f"Код подтверждения: {code}\n\nКод действует ограниченное время.",
        )

    async def send_password_reset_email(self, *, email: str, code: str) -> None:
        await self._send(
            recipient=email,
            subject="Восстановление пароля — AllWashing",
            body=f"Код восстановления: {code}\n\nЕсли это были не вы, проигнорируйте письмо.",
        )

    async def send_security_notification(self, *, email: str, message: str) -> None:
        await self._send(
            recipient=email,
            subject="Безопасность аккаунта — AllWashing",
            body=message,
        )

    async def _send(self, *, recipient: str, subject: str, body: str) -> None:
        await asyncio.to_thread(self._send_sync, recipient, subject, body)

    def _send_sync(self, recipient: str, subject: str, body: str) -> None:
        settings = self._settings
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = f"{settings.smtp_from_name} <{settings.smtp_from_email}>"
        message["To"] = recipient
        message.set_content(body)
        with smtplib.SMTP(self._host, settings.smtp_port, timeout=15) as client:
            if settings.smtp_use_tls:
                client.starttls()
            if settings.smtp_username:
                password = (
                    settings.smtp_password.get_secret_value() if settings.smtp_password else ""
                )
                client.login(settings.smtp_username, password)
            client.send_message(message)

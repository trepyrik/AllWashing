"""Send one explicitly confirmed SMS.BY smoke message to a configured test phone."""

import argparse
import asyncio
import os
import secrets

from app.core.config import AppEnvironment, get_settings
from app.integrations.sms.factory import get_sms_delivery_service
from app.modules.auth.service import normalize_phone


def _mask_phone(phone: str) -> str:
    return f"{phone[:6]}****{phone[-3:]}"


async def _run(phone: str, *, poll_seconds: float, max_polls: int) -> None:
    settings = get_settings()
    if settings.env not in {AppEnvironment.STAGING, AppEnvironment.PRODUCTION}:
        raise RuntimeError("Real SMS smoke tests require APP_ENV=staging or production")
    if settings.sms_provider not in {"smsby", "router"}:
        raise RuntimeError("Set BACKEND_SMS_PROVIDER=smsby or router for the real smoke test")

    normalized = normalize_phone(phone)
    request_id = secrets.token_urlsafe(18)
    service = get_sms_delivery_service(settings)
    result = await service.send_otp(
        phone=normalized,
        message="AllWashing SMS.BY delivery test",
        request_id=request_id,
    )
    print(f"provider={result.provider} phone={_mask_phone(normalized)}")
    print(f"accepted={result.accepted} status={result.status} message_id={result.message_id}")
    if not result.accepted or result.message_id is None:
        return

    for _ in range(max_polls):
        await asyncio.sleep(poll_seconds)
        status = await service.get_delivery_status(
            provider=result.provider,
            message_id=result.message_id,
        )
        print(f"delivery_status={status}")
        if status.value in {"DELIVERED", "FAILED", "EXPIRED"}:
            break


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phone", default=os.getenv("SMS_TEST_PHONE"))
    parser.add_argument("--poll-seconds", type=float, default=5.0)
    parser.add_argument("--max-polls", type=int, default=12)
    parser.add_argument(
        "--yes",
        action="store_true",
        help="confirm that a real SMS will be sent",
    )
    args = parser.parse_args()
    if not args.phone:
        parser.error("provide --phone or SMS_TEST_PHONE")
    print("WARNING: this command sends one real SMS.BY message and may incur a charge.")
    if not args.yes:
        print("Re-run with --yes after confirming the destination is an authorized test phone.")
        return
    asyncio.run(_run(args.phone, poll_seconds=args.poll_seconds, max_polls=args.max_polls))


if __name__ == "__main__":
    main()

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.factory import get_payment_provider
from app.modules.payment_accounts.credentials import (
    PaymentCredentialResolver,
    get_payment_credential_resolver,
)
from app.modules.payments.bepaid_webhook_service import (
    process_bepaid_webhook,
    read_bounded_webhook_body,
    validate_webhook_envelope,
    webhook_authentication_error,
)
from app.modules.payments.webhook_service import process_webhook

router = APIRouter(prefix="/payments/webhooks", tags=["payment-webhooks"])


def get_bepaid_webhook_credential_resolver() -> PaymentCredentialResolver:
    return get_payment_credential_resolver()


@router.post("/fake")
async def fake_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    provider: Annotated[PaymentProvider, Depends(get_payment_provider)],
    signature: Annotated[str, Header(alias="X-Fake-Signature")],
) -> dict[str, str | bool]:
    return await process_webhook(
        db, provider=provider, raw_body=await request.body(), signature=signature
    )


@router.post("/bepaid")
async def bepaid_webhook(
    request: Request,
    db: Annotated[AsyncSession, Depends(get_db)],
    credential_resolver: Annotated[
        PaymentCredentialResolver, Depends(get_bepaid_webhook_credential_resolver)
    ],
) -> dict[str, str | bool]:
    from app.core.config import get_settings

    settings = get_settings()
    validate_webhook_envelope(
        content_type=request.headers.get("Content-Type"),
        content_length=request.headers.get("Content-Length"),
        max_body_bytes=settings.payment_webhook_max_body_bytes,
    )
    authorization_values = request.headers.getlist("Authorization")
    signature_values = request.headers.getlist("Content-Signature")
    if len(authorization_values) != 1 or len(signature_values) != 1:
        raise webhook_authentication_error()
    raw_body = await read_bounded_webhook_body(request, settings.payment_webhook_max_body_bytes)
    return await process_bepaid_webhook(
        db,
        raw_body=raw_body,
        authorization=authorization_values[0],
        content_signature=signature_values[0],
        credential_resolver=credential_resolver,
        settings=settings,
    )

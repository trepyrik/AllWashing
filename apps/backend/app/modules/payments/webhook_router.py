from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.factory import get_payment_provider
from app.modules.payments.webhook_service import process_webhook

router = APIRouter(prefix="/payments/webhooks", tags=["payment-webhooks"])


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

"""Run a fake hosted subscription authorization through durable capture."""

import asyncio
from uuid import uuid4

from sqlalchemy import select

import app.db.models  # noqa: F401
from app.core.database import SessionFactory
from app.integrations.payment_provider.fake import FakePaymentProvider, sign_fake_webhook
from app.modules.payment_accounts.credentials import get_payment_credential_resolver
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationType,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import PaymentSettlementProcessor
from app.modules.payments.webhook_service import process_webhook
from app.modules.subscriptions.models import SubscriptionPlan, SubscriptionPlanCode
from app.modules.subscriptions.service import create_purchase, get_effective_subscription
from app.modules.users.models import User
from scripts.seed_demo import main as seed_demo


async def main() -> None:
    await seed_demo()
    provider = FakePaymentProvider()
    async with SessionFactory() as db:
        user = await db.scalar(select(User).where(User.phone == "+375290000004"))
        if user is None:
            user = User(phone="+375290000004")
            db.add(user)
            await db.commit()
            await db.refresh(user)
        plan = await db.scalar(
            select(SubscriptionPlan).where(SubscriptionPlan.code == SubscriptionPlanCode.PLUS)
        )
        if plan is None:
            raise RuntimeError("PLUS plan is missing")
        user_id = user.id
        await db.commit()
        purchase = await create_purchase(
            db,
            user=user,
            plan_id=plan.id,
            idempotency_key=f"demo-subscription-{uuid4()}",
            provider=provider,
        )
        payment = await db.get(PaymentTransaction, purchase.payment_id)
        assert payment is not None and payment.provider_payment_id is not None
        raw, signature = sign_fake_webhook(
            {
                "event_id": str(uuid4()),
                "provider_payment_id": payment.provider_payment_id,
                "event_type": "authorization.succeeded",
                "amount_minor": payment.card_amount_minor,
                "currency": payment.currency,
            }
        )
        await db.rollback()
        await process_webhook(db, provider=provider, raw_body=raw, signature=signature)
        operation = await db.scalar(
            select(PaymentProviderOperation).where(
                PaymentProviderOperation.payment_id == payment.id,
                PaymentProviderOperation.operation_type == PaymentProviderOperationType.CAPTURE,
            )
        )
        if operation is None:
            raise RuntimeError("Subscription capture operation was not queued")
        operation_id = operation.id
        await db.rollback()
        processor = PaymentSettlementProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
            operation_id=operation_id,
        )
        await processor.process_next()
        await db.refresh(payment)
        effective = await get_effective_subscription(db, user_id)
        if payment.status != PaymentStatus.PAID or effective.plan.code != SubscriptionPlanCode.PLUS:
            outcome = f"{payment.status.value}/{effective.plan.code.value}"
            raise RuntimeError(f"Subscription acceptance failed: {outcome}")
        print(f"Subscription order: {purchase.order_id}")
        print(f"Payment: {payment.id} ({payment.status.value})")
        print(f"Effective plan: {effective.plan.code.value}")
        print("Equipment commands: none (subscription purpose)")


if __name__ == "__main__":
    asyncio.run(main())

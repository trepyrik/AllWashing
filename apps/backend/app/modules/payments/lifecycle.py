from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.payments.models import PaymentPurpose, PaymentTransaction


async def continue_after_trusted_authorization(
    db: AsyncSession, payment: PaymentTransaction
) -> None:
    """Dispatch purpose-specific work after a trusted provider authorization."""
    if payment.purpose == PaymentPurpose.SESSION_TOP_UP:
        from app.modules.wash_sessions.top_up_service import authorize_top_up_and_create_command

        await authorize_top_up_and_create_command(db, payment)
    elif payment.purpose == PaymentPurpose.SUBSCRIPTION_PURCHASE:
        from app.modules.subscriptions.service import authorize_purchase_and_enqueue_capture

        await authorize_purchase_and_enqueue_capture(db, payment)
    else:
        from app.modules.wash_sessions.service import create_initial_session_and_command

        await create_initial_session_and_command(db, payment)


async def synchronize_purpose_state(db: AsyncSession, payment: PaymentTransaction) -> None:
    """Synchronize only the domain object belonging to this payment purpose."""
    if payment.purpose == PaymentPurpose.SESSION_TOP_UP:
        from app.modules.wash_sessions.top_up_service import synchronize_top_up_with_payment

        await synchronize_top_up_with_payment(db, payment)
    elif payment.purpose == PaymentPurpose.SUBSCRIPTION_PURCHASE:
        from app.modules.subscriptions.service import synchronize_subscription_with_payment

        await synchronize_subscription_with_payment(db, payment)

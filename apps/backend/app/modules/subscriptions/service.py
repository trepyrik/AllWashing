import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.correlation import current_or_create_request_id
from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.integrations.payment_provider.base import PaymentProvider
from app.integrations.payment_provider.errors import ProviderError, to_safe_domain_error
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.modules.audit.service import add_audit
from app.modules.car_washes.models import CarWash
from app.modules.payment_accounts.credentials import (
    PaymentCredentialResolver,
    get_payment_credential_resolver,
)
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountStatus,
)
from app.modules.payment_accounts.resolver import runtime_account_mode
from app.modules.payments.models import (
    PaymentProviderOperationType,
    PaymentPurpose,
    PaymentStatus,
    PaymentTransaction,
)
from app.modules.payments.provider_operations import enqueue_provider_operation
from app.modules.payments.state_machine import PaymentStateMachine
from app.modules.subscriptions.models import (
    SubscriptionOrder,
    SubscriptionOrderStatus,
    SubscriptionPlan,
    SubscriptionPlanCarWash,
    SubscriptionPlanCode,
    UserSubscription,
    UserSubscriptionStatus,
)
from app.modules.subscriptions.schemas import (
    CurrentSubscriptionResponse,
    SubscriptionPlanAssignmentUpdate,
    SubscriptionPlanResponse,
    SubscriptionPlanUpdate,
    SubscriptionPurchaseResponse,
)
from app.modules.users.models import User

PLAN_LEVEL = {
    SubscriptionPlanCode.FREE: 0,
    SubscriptionPlanCode.PLUS: 1,
    SubscriptionPlanCode.MAX: 2,
}


@dataclass(frozen=True)
class EffectiveSubscription:
    plan: SubscriptionPlan
    subscription: UserSubscription | None


def utc_now() -> datetime:
    return datetime.now(UTC)


async def get_plan_by_code(db: AsyncSession, code: SubscriptionPlanCode) -> SubscriptionPlan:
    plan = await db.scalar(select(SubscriptionPlan).where(SubscriptionPlan.code == code))
    if plan is None:
        raise RuntimeError(f"Required subscription plan {code.value} is missing")
    return plan


async def get_effective_subscription(
    db: AsyncSession, user_id: UUID | None, *, now: datetime | None = None
) -> EffectiveSubscription:
    current_time = now or utc_now()
    if user_id is not None:
        subscription = await db.scalar(
            select(UserSubscription)
            .where(
                UserSubscription.user_id == user_id,
                UserSubscription.status == UserSubscriptionStatus.ACTIVE,
                UserSubscription.starts_at <= current_time,
                UserSubscription.expires_at > current_time,
            )
            .options(selectinload(UserSubscription.plan))
            .order_by(UserSubscription.expires_at.desc(), UserSubscription.created_at.desc())
            .limit(1)
        )
        if subscription is not None and subscription.plan.is_active:
            return EffectiveSubscription(subscription.plan, subscription)
    return EffectiveSubscription(await get_plan_by_code(db, SubscriptionPlanCode.FREE), None)


async def required_plan_for_wash(db: AsyncSession, car_wash_id: UUID) -> SubscriptionPlanCode:
    codes = set(
        (
            await db.scalars(
                select(SubscriptionPlan.code)
                .join(
                    SubscriptionPlanCarWash,
                    SubscriptionPlanCarWash.plan_id == SubscriptionPlan.id,
                )
                .where(
                    SubscriptionPlanCarWash.car_wash_id == car_wash_id,
                    SubscriptionPlan.is_active.is_(True),
                )
            )
        ).all()
    )
    if SubscriptionPlanCode.FREE in codes:
        return SubscriptionPlanCode.FREE
    if SubscriptionPlanCode.PLUS in codes:
        return SubscriptionPlanCode.PLUS
    return SubscriptionPlanCode.MAX


async def access_for_wash(
    db: AsyncSession, *, user_id: UUID | None, car_wash_id: UUID
) -> tuple[bool, SubscriptionPlanCode, SubscriptionPlanCode]:
    effective = await get_effective_subscription(db, user_id)
    required = await required_plan_for_wash(db, car_wash_id)
    return (
        PLAN_LEVEL[effective.plan.code] >= PLAN_LEVEL[required],
        effective.plan.code,
        required,
    )


async def require_wash_access(db: AsyncSession, *, user_id: UUID | None, car_wash_id: UUID) -> None:
    wash = await db.get(CarWash, car_wash_id)
    if wash is None or not wash.is_integrated:
        raise ForbiddenError(
            "catalog_only_wash",
            "This wash is listed for discovery only and is not integrated with AllWashing",
        )
    allowed, current, required = await access_for_wash(db, user_id=user_id, car_wash_id=car_wash_id)
    if not allowed:
        raise ForbiddenError(
            "subscription_upgrade_required",
            f"This car wash requires {required.value}; current plan is {current.value}",
        )


async def catalog(db: AsyncSession, user_id: UUID | None) -> list[SubscriptionPlanResponse]:
    effective = await get_effective_subscription(db, user_id)
    plans = list(
        (await db.scalars(select(SubscriptionPlan).order_by(SubscriptionPlan.sort_order))).all()
    )
    active_washes = int(
        await db.scalar(
            select(func.count()).select_from(CarWash).where(CarWash.is_active.is_(True))
        )
        or 0
    )
    assignment_rows = (
        await db.execute(
            select(SubscriptionPlan.code, func.count(SubscriptionPlanCarWash.id))
            .outerjoin(
                SubscriptionPlanCarWash,
                SubscriptionPlanCarWash.plan_id == SubscriptionPlan.id,
            )
            .group_by(SubscriptionPlan.code)
        )
    ).all()
    assignment_counts: dict[SubscriptionPlanCode, int] = {
        code: int(count) for code, count in assignment_rows
    }
    free_count = int(assignment_counts.get(SubscriptionPlanCode.FREE, 0))
    plus_count = int(assignment_counts.get(SubscriptionPlanCode.PLUS, 0))
    result: list[SubscriptionPlanResponse] = []
    for plan in plans:
        count = {
            SubscriptionPlanCode.FREE: free_count,
            SubscriptionPlanCode.PLUS: free_count + plus_count,
            SubscriptionPlanCode.MAX: active_washes,
        }[plan.code]
        result.append(
            SubscriptionPlanResponse(
                id=plan.id,
                code=plan.code.value,
                name=plan.name,
                description=plan.description,
                price_minor=plan.price_minor,
                currency=plan.currency,
                duration_days=plan.duration_days,
                is_active=plan.is_active,
                includes_all_washes=plan.includes_all_washes,
                sort_order=plan.sort_order,
                is_current=plan.code == effective.plan.code,
                is_purchasable=(
                    plan.is_active
                    and plan.code != SubscriptionPlanCode.FREE
                    and plan.price_minor > 0
                    and plan.provider_account_id is not None
                ),
                included_wash_count=count,
                provider_account_id=plan.provider_account_id,
            )
        )
    return result


async def current_subscription(db: AsyncSession, user_id: UUID) -> CurrentSubscriptionResponse:
    effective = await get_effective_subscription(db, user_id)
    subscription = effective.subscription
    return CurrentSubscriptionResponse(
        plan_id=effective.plan.id,
        code=effective.plan.code.value,
        name=effective.plan.name,
        starts_at=subscription.starts_at if subscription else None,
        expires_at=subscription.expires_at if subscription else None,
        is_fallback=subscription is None,
    )


def _purchase_response(
    order: SubscriptionOrder, payment: PaymentTransaction
) -> SubscriptionPurchaseResponse:
    return SubscriptionPurchaseResponse(
        order_id=order.id,
        payment_id=payment.id,
        plan_id=order.plan_id,
        status=order.status.value,
        payment_status=payment.status.value,
        amount_minor=order.amount_minor,
        currency=order.currency,
        checkout_url=payment.checkout_url,
        expires_at=payment.checkout_expires_at,
    )


async def create_purchase(
    db: AsyncSession,
    *,
    user: User,
    plan_id: UUID,
    idempotency_key: str,
    provider: PaymentProvider | None = None,
    credential_resolver: PaymentCredentialResolver | None = None,
) -> SubscriptionPurchaseResponse:
    request_hash = hashlib.sha256(str(plan_id).encode()).hexdigest()
    provider_error: ProviderError | None = None
    async with db.begin():
        existing = await db.scalar(
            select(SubscriptionOrder).where(
                SubscriptionOrder.user_id == user.id,
                SubscriptionOrder.idempotency_key == idempotency_key,
            )
        )
        if existing is not None:
            if existing.request_hash != request_hash:
                raise ConflictError(
                    "idempotency_key_reused", "Idempotency-Key was used with another payload"
                )
            payment = await db.scalar(
                select(PaymentTransaction).where(
                    PaymentTransaction.subscription_order_id == existing.id
                )
            )
            if payment is None:
                raise ConflictError("subscription_order_incomplete", "Purchase requires support")
            return _purchase_response(existing, payment)
        plan = await db.get(SubscriptionPlan, plan_id, with_for_update=True)
        if plan is None or not plan.is_active:
            raise NotFoundError("subscription_plan_not_found", "Subscription plan not found")
        if plan.code == SubscriptionPlanCode.FREE:
            raise ConflictError("free_plan_requires_no_payment", "FREE requires no payment")
        if plan.price_minor <= 0 or plan.provider_account_id is None:
            raise ConflictError(
                "subscription_plan_not_purchasable",
                "Subscription plan is not available for purchase",
            )
        account = await db.get(
            PaymentProviderAccount, plan.provider_account_id, with_for_update=True
        )
        if (
            account is None
            or account.status != PaymentProviderAccountStatus.ACTIVE
            or account.provider_mode != runtime_account_mode(get_settings())
        ):
            raise ConflictError(
                "subscription_payment_account_unavailable", "Subscription checkout is unavailable"
            )
        credentials = credential_resolver or get_payment_credential_resolver()
        selected_provider = provider or await get_payment_provider_for_account(account, credentials)
        if selected_provider.name != account.provider:
            raise ConflictError("subscription_payment_account_mismatch", "Checkout is unavailable")
        now = utc_now()
        checkout_expires_at = now + timedelta(seconds=get_settings().payment_checkout_ttl_seconds)
        order = SubscriptionOrder(
            user_id=user.id,
            plan_id=plan.id,
            status=SubscriptionOrderStatus.PAYMENT_PENDING,
            amount_minor=plan.price_minor,
            currency=plan.currency,
            duration_days=plan.duration_days,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
        )
        db.add(order)
        await db.flush()
        payment = PaymentTransaction(
            user_id=user.id,
            company_id=account.company_id,
            car_wash_id=None,
            station_id=None,
            reservation_id=None,
            wash_session_id=None,
            subscription_order_id=order.id,
            purpose=PaymentPurpose.SUBSCRIPTION_PURCHASE,
            tariff_version_id=None,
            provider=account.provider,
            provider_account_id=account.id,
            provider_merchant_id=account.external_merchant_id,
            amount_minor=order.amount_minor,
            bonus_amount_minor=0,
            card_amount_minor=order.amount_minor,
            currency=order.currency,
            idempotency_key=f"subscription:{idempotency_key}",
            request_hash=request_hash,
            payment_method="BANK_CARD",
            save_card=False,
            checkout_expires_at=checkout_expires_at,
        )
        db.add(payment)
        await db.flush()
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.CREATED,
            new_status=PaymentStatus.CHECKOUT_PENDING,
            db=db,
        )
        try:
            authorization = await selected_provider.create_authorization(
                payment_id=str(payment.id),
                amount_minor=payment.card_amount_minor,
                currency=payment.currency,
                request_id=current_or_create_request_id(),
                expires_at=checkout_expires_at,
            )
        except ProviderError as exc:
            provider_error = exc
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CHECKOUT_PENDING,
                new_status=PaymentStatus.MANUAL_REVIEW if exc.ambiguous else PaymentStatus.FAILED,
                db=db,
                failure_code="provider_state_ambiguous" if exc.ambiguous else exc.code,
                failure_message="Purchase requires support"
                if exc.ambiguous
                else exc.public_message,
            )
            order.status = (
                SubscriptionOrderStatus.MANUAL_REVIEW
                if exc.ambiguous
                else SubscriptionOrderStatus.FAILED
            )
        else:
            payment.provider_payment_id = authorization.provider_payment_id
            payment.checkout_url = authorization.checkout_url
            PaymentStateMachine.transition(
                payment,
                expected_status=PaymentStatus.CHECKOUT_PENDING,
                new_status=(
                    PaymentStatus.CUSTOMER_ACTION_REQUIRED
                    if authorization.customer_action_required
                    else PaymentStatus.AUTHORIZATION_PENDING
                ),
                db=db,
            )
        add_audit(
            db,
            event_type="subscription_purchase_created",
            entity_type="subscription_order",
            entity_id=order.id,
            actor_user_id=user.id,
            data={"plan_id": str(plan.id), "amount_minor": order.amount_minor},
        )
    if provider_error is not None:
        raise to_safe_domain_error(provider_error)
    return _purchase_response(order, payment)


async def get_purchase(
    db: AsyncSession, *, user: User, order_id: UUID
) -> SubscriptionPurchaseResponse:
    order = await db.scalar(
        select(SubscriptionOrder).where(
            SubscriptionOrder.id == order_id, SubscriptionOrder.user_id == user.id
        )
    )
    if order is None:
        raise NotFoundError("subscription_order_not_found", "Subscription purchase not found")
    payment = await db.scalar(
        select(PaymentTransaction).where(PaymentTransaction.subscription_order_id == order.id)
    )
    if payment is None:
        raise ConflictError("subscription_order_incomplete", "Purchase requires support")
    return _purchase_response(order, payment)


async def authorize_purchase_and_enqueue_capture(
    db: AsyncSession, payment: PaymentTransaction
) -> None:
    if payment.purpose != PaymentPurpose.SUBSCRIPTION_PURCHASE:
        return
    if payment.status == PaymentStatus.AUTHORIZED:
        PaymentStateMachine.transition(
            payment,
            expected_status=PaymentStatus.AUTHORIZED,
            new_status=PaymentStatus.CAPTURE_PENDING,
            db=db,
        )
        await enqueue_provider_operation(
            db, payment=payment, operation_type=PaymentProviderOperationType.CAPTURE
        )


async def synchronize_subscription_with_payment(
    db: AsyncSession, payment: PaymentTransaction
) -> None:
    if payment.purpose != PaymentPurpose.SUBSCRIPTION_PURCHASE:
        return
    order = await db.scalar(
        select(SubscriptionOrder)
        .where(SubscriptionOrder.id == payment.subscription_order_id)
        .with_for_update()
    )
    if order is None:
        raise ConflictError("subscription_order_missing", "Subscription purchase requires support")
    if payment.status == PaymentStatus.PAID and order.status != SubscriptionOrderStatus.ACTIVE:
        now = utc_now()
        await db.execute(
            update(UserSubscription)
            .where(
                UserSubscription.user_id == order.user_id,
                UserSubscription.status == UserSubscriptionStatus.ACTIVE,
            )
            .values(status=UserSubscriptionStatus.SUPERSEDED, updated_at=now)
        )
        existing = await db.scalar(
            select(UserSubscription).where(UserSubscription.payment_id == payment.id)
        )
        if existing is None:
            db.add(
                UserSubscription(
                    user_id=order.user_id,
                    plan_id=order.plan_id,
                    payment_id=payment.id,
                    status=UserSubscriptionStatus.ACTIVE,
                    starts_at=now,
                    expires_at=now + timedelta(days=order.duration_days),
                )
            )
        order.status = SubscriptionOrderStatus.ACTIVE
        add_audit(
            db,
            event_type="subscription_activated",
            entity_type="subscription_order",
            entity_id=order.id,
            actor_user_id=order.user_id,
            data={"payment_id": str(payment.id), "plan_id": str(order.plan_id)},
        )
    elif payment.status in {PaymentStatus.FAILED, PaymentStatus.CANCELLED}:
        order.status = SubscriptionOrderStatus.FAILED
    elif payment.status == PaymentStatus.MANUAL_REVIEW:
        order.status = SubscriptionOrderStatus.MANUAL_REVIEW


async def update_plan(
    db: AsyncSession, *, plan_id: UUID, payload: SubscriptionPlanUpdate, actor_user_id: UUID
) -> SubscriptionPlan:
    plan = await db.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise NotFoundError("subscription_plan_not_found", "Subscription plan not found")
    changes = payload.model_dump(exclude_unset=True)
    if plan.code == SubscriptionPlanCode.FREE and changes.get("price_minor", 0) != 0:
        raise ConflictError("free_plan_must_be_free", "FREE plan price must remain zero")
    if plan.code == SubscriptionPlanCode.MAX:
        plan.includes_all_washes = True
    for field, value in changes.items():
        setattr(plan, field, value)
    add_audit(
        db,
        event_type="subscription_plan_updated",
        entity_type="subscription_plan",
        entity_id=plan.id,
        actor_user_id=actor_user_id,
        data={"fields": sorted(changes)},
    )
    await db.commit()
    await db.refresh(plan)
    return plan


async def replace_assignments(
    db: AsyncSession,
    *,
    plan_id: UUID,
    payload: SubscriptionPlanAssignmentUpdate,
    actor_user_id: UUID,
) -> None:
    plan = await db.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise NotFoundError("subscription_plan_not_found", "Subscription plan not found")
    if plan.code == SubscriptionPlanCode.MAX:
        raise ConflictError("max_includes_all_washes", "MAX assignments are not configurable")
    unique_ids = set(payload.car_wash_ids)
    found = set(
        (await db.scalars(select(CarWash.id).where(CarWash.id.in_(unique_ids)))).all()
        if unique_ids
        else []
    )
    if found != unique_ids:
        raise NotFoundError("car_wash_not_found", "One or more car washes were not found")
    await db.execute(
        delete(SubscriptionPlanCarWash).where(SubscriptionPlanCarWash.plan_id == plan.id)
    )
    db.add_all(
        [SubscriptionPlanCarWash(plan_id=plan.id, car_wash_id=wash_id) for wash_id in unique_ids]
    )
    add_audit(
        db,
        event_type="subscription_plan_assignments_replaced",
        entity_type="subscription_plan",
        entity_id=plan.id,
        actor_user_id=actor_user_id,
        data={"wash_count": len(unique_ids)},
    )
    await db.commit()

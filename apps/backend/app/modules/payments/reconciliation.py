from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import structlog
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, DomainError
from app.integrations.payment_provider.base import (
    PaymentProvider,
    ProviderOperationState,
    ProviderOperationTransaction,
)
from app.integrations.payment_provider.errors import ProviderError
from app.integrations.payment_provider.factory import get_payment_provider_for_account
from app.integrations.payment_provider.http import PaymentHttpClient
from app.modules.audit.service import add_audit
from app.modules.payment_accounts.credentials import PaymentCredentialResolver
from app.modules.payment_accounts.models import (
    PaymentProviderAccount,
    PaymentProviderAccountMode,
    PaymentProviderAccountStatus,
)
from app.modules.payments.models import (
    PaymentProviderOperation,
    PaymentProviderOperationStatus,
    PaymentProviderOperationType,
    PaymentReconciliationStatus,
    PaymentStatus,
    PaymentTransaction,
    Refund,
    RefundStatus,
)
from app.modules.payments.provider_operations import (
    _validate_operation_binding,
    _validate_refund_operation_binding,
)
from app.modules.payments.state_machine import (
    SETTLEMENT_REPAIRABLE_REVIEW_CODES,
    PaymentStateMachine,
)

logger = structlog.get_logger()
type AfterProviderQuery = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class ReconciliationClaim:
    operation_id: UUID
    claim_token: str
    payment_id: UUID
    provider_account_id: UUID
    merchant_id: str
    operation_type: PaymentProviderOperationType
    provider_operation_id: str | None
    parent_provider_transaction_id: str
    amount_minor: int
    currency: str
    tracking_id: str
    request_id: str
    attempt: int
    refund_id: UUID | None = None


class PaymentReconciliationProcessor:
    """Observe provider truth for unresolved CAPTURE, VOID, and REFUND operations."""

    def __init__(
        self,
        db: AsyncSession,
        *,
        credential_resolver: PaymentCredentialResolver,
        settings: Settings | None = None,
        http_client: PaymentHttpClient | None = None,
        operation_id: UUID | None = None,
    ) -> None:
        self.db = db
        self.credential_resolver = credential_resolver
        self.settings = settings or get_settings()
        self.http_client = http_client
        self.operation_id = operation_id

    async def claim_next(self) -> ReconciliationClaim | None:
        async with self.db.begin():
            return await self._claim_next(datetime.now(UTC))

    async def process_next(self, *, after_provider_query: AfterProviderQuery | None = None) -> bool:
        if not self.settings.payment_reconciliation_enabled:
            return False
        claim = await self.claim_next()
        if claim is None:
            return False
        candidates: tuple[ProviderOperationTransaction, ...]
        try:
            provider = await self._provider_for_claim(claim)
        except (DomainError, RuntimeError) as exc:
            code = exc.code if isinstance(exc, DomainError) else "provider_configuration_error"
            await self._finalize_mismatch(claim, code=code)
            return True

        try:
            if claim.provider_operation_id is not None:
                candidate = await provider.query_operation_by_uid(
                    provider_operation_id=claim.provider_operation_id,
                    request_id=claim.request_id,
                )
                candidates = () if candidate is None else (candidate,)
                queried_by_uid = True
            else:
                candidates = await provider.query_operations_by_tracking_id(
                    tracking_id=claim.tracking_id,
                    request_id=claim.request_id,
                )
                queried_by_uid = False
        except ProviderError as exc:
            if after_provider_query is not None:
                await after_provider_query()
            await self._finalize_pending(claim, code=exc.code, event="pending")
            return True

        if after_provider_query is not None:
            await after_provider_query()
        await self._finalize_candidates(
            claim,
            candidates=candidates,
            queried_by_uid=queried_by_uid,
        )
        return True

    async def process_available(self, *, limit: int | None = None) -> int:
        maximum = limit or self.settings.payment_reconciliation_batch_size
        processed = 0
        while processed < maximum and await self.process_next():
            processed += 1
        return processed

    async def _claim_next(self, now: datetime) -> ReconciliationClaim | None:
        while True:
            statement = select(PaymentProviderOperation).where(
                PaymentProviderOperation.status == PaymentProviderOperationStatus.UNKNOWN,
                or_(
                    (
                        PaymentProviderOperation.reconciliation_status
                        == PaymentReconciliationStatus.PENDING
                    )
                    & (PaymentProviderOperation.next_reconciliation_at <= now),
                    (
                        PaymentProviderOperation.reconciliation_status
                        == PaymentReconciliationStatus.PROCESSING
                    )
                    & (PaymentProviderOperation.reconciliation_lease_expires_at <= now),
                ),
            )
            if self.operation_id is not None:
                statement = statement.where(PaymentProviderOperation.id == self.operation_id)
            operation = await self.db.scalar(
                statement.order_by(
                    PaymentProviderOperation.next_reconciliation_at,
                    PaymentProviderOperation.created_at,
                )
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if operation is None:
                return None
            payment = await self.db.scalar(
                select(PaymentTransaction)
                .where(PaymentTransaction.id == operation.payment_id)
                .with_for_update()
            )
            if payment is None:
                await self._exhaust(operation, None, now, code="reconciliation_payment_missing")
                continue
            refund: Refund | None = None
            capture: PaymentProviderOperation | None = None
            if operation.operation_type == PaymentProviderOperationType.REFUND:
                refund = await self.db.scalar(
                    select(Refund).where(Refund.id == operation.refund_id).with_for_update()
                )
                if refund is not None and refund.capture_operation_id is not None:
                    capture = await self.db.scalar(
                        select(PaymentProviderOperation)
                        .where(PaymentProviderOperation.id == refund.capture_operation_id)
                        .with_for_update()
                    )
            if self._bounds_exhausted(operation, now):
                await self._exhaust(
                    operation,
                    payment,
                    now,
                    code="reconciliation_horizon_exhausted",
                    refund=refund,
                )
                continue
            try:
                _validate_operation_binding(operation, payment)
                if operation.operation_type == PaymentProviderOperationType.REFUND:
                    if refund is None or capture is None:
                        raise ConflictError(
                            "refund_binding_missing", "Refund binding is unavailable"
                        )
                    _validate_refund_operation_binding(operation, payment, refund, capture)
            except ConflictError:
                await self._security_review(
                    operation,
                    payment,
                    now,
                    code="reconciliation_binding_invalid",
                    event="payment_reconciliation_failed",
                    refund=refund,
                )
                continue
            account = await self.db.get(PaymentProviderAccount, operation.provider_account_id)
            if (
                account is None
                or account.status != PaymentProviderAccountStatus.ACTIVE
                or account.company_id != payment.company_id
                or payment.provider_account_id != account.id
                or payment.provider_merchant_id != account.external_merchant_id
                or (
                    operation.operation_type == PaymentProviderOperationType.REFUND
                    and (
                        account.provider != "bepaid"
                        or account.provider_mode != PaymentProviderAccountMode.SANDBOX
                    )
                )
            ):
                await self._security_review(
                    operation,
                    payment,
                    now,
                    code="reconciliation_account_binding_invalid",
                    event="payment_reconciliation_failed",
                    refund=refund,
                )
                continue

            recovered = operation.reconciliation_status == PaymentReconciliationStatus.PROCESSING
            token = str(uuid4())
            operation.reconciliation_status = PaymentReconciliationStatus.PROCESSING
            operation.reconciliation_claim_token = token
            operation.reconciliation_attempt_count += 1
            operation.reconciliation_started_at = operation.reconciliation_started_at or now
            operation.reconciliation_lease_expires_at = now + timedelta(
                seconds=self.settings.payment_reconciliation_lease_seconds
            )
            operation.next_reconciliation_at = None
            operation.reconciliation_error_code = None
            operation.updated_at = now
            add_audit(
                self.db,
                event_type=(
                    "payment_reconciliation_lease_recovered"
                    if recovered
                    else "payment_reconciliation_claimed"
                ),
                entity_type="payment_provider_operation",
                entity_id=operation.id,
                actor_user_id=payment.user_id,
                data=_audit_data(operation),
            )
            return ReconciliationClaim(
                operation_id=operation.id,
                claim_token=token,
                payment_id=payment.id,
                provider_account_id=account.id,
                merchant_id=account.external_merchant_id,
                operation_type=operation.operation_type,
                provider_operation_id=operation.provider_operation_id,
                parent_provider_transaction_id=operation.parent_provider_transaction_id or "",
                amount_minor=operation.amount_minor,
                currency=operation.currency,
                tracking_id=operation.provider_tracking_id,
                request_id=operation.request_id,
                attempt=operation.reconciliation_attempt_count,
                refund_id=operation.refund_id,
            )

    async def _provider_for_claim(self, claim: ReconciliationClaim) -> PaymentProvider:
        async with self.db.begin():
            account = await self.db.get(PaymentProviderAccount, claim.provider_account_id)
            payment = await self.db.get(PaymentTransaction, claim.payment_id)
            if account is None or payment is None:
                raise ConflictError("reconciliation_binding_missing", "Binding is missing")
            if (
                account.status != PaymentProviderAccountStatus.ACTIVE
                or account.company_id != payment.company_id
                or payment.provider_account_id != account.id
                or payment.provider_merchant_id != account.external_merchant_id
                or account.external_merchant_id != claim.merchant_id
                or (
                    claim.operation_type == PaymentProviderOperationType.REFUND
                    and (
                        account.provider != "bepaid"
                        or account.provider_mode != PaymentProviderAccountMode.SANDBOX
                    )
                )
            ):
                raise ConflictError("reconciliation_binding_invalid", "Binding is invalid")
        logger.info(
            "payment_reconciliation_provider_query",
            payment_id=str(claim.payment_id),
            provider_operation_db_id=str(claim.operation_id),
            provider_operation_id=claim.provider_operation_id,
            provider_account_id=str(claim.provider_account_id),
            operation_type=claim.operation_type.value,
            reconciliation_attempt=claim.attempt,
            request_id=claim.request_id,
        )
        return await get_payment_provider_for_account(
            account,
            self.credential_resolver,
            settings=self.settings,
            http_client=self.http_client,
        )

    async def _finalize_candidates(
        self,
        claim: ReconciliationClaim,
        *,
        candidates: tuple[ProviderOperationTransaction, ...],
        queried_by_uid: bool,
    ) -> None:
        if queried_by_uid:
            if not candidates:
                await self._finalize_pending(claim, code="provider_not_found", event="not_found")
                return
            candidate = candidates[0]
            if not _strict_match(candidate, claim):
                await self._finalize_mismatch(claim, code="reconciliation_provider_mismatch")
                return
        else:
            strict = tuple(candidate for candidate in candidates if _strict_match(candidate, claim))
            if not strict:
                await self._finalize_pending(claim, code="provider_not_found", event="not_found")
                return
            if len(strict) > 1:
                await self._finalize_mismatch(
                    claim,
                    code="reconciliation_ambiguous",
                    event="payment_reconciliation_ambiguous",
                )
                return
            candidate = strict[0]
        await self._finalize_candidate(claim, candidate)

    async def _finalize_candidate(
        self, claim: ReconciliationClaim, candidate: ProviderOperationTransaction
    ) -> None:
        async with self.db.begin():
            operation, payment = await self._locked_claim(claim)
            if operation is None or payment is None:
                return
            refund = (
                await self.db.scalar(
                    select(Refund).where(Refund.id == operation.refund_id).with_for_update()
                )
                if operation.operation_type == PaymentProviderOperationType.REFUND
                else None
            )
            capture = (
                await self.db.scalar(
                    select(PaymentProviderOperation)
                    .where(PaymentProviderOperation.id == refund.capture_operation_id)
                    .with_for_update()
                )
                if refund is not None and refund.capture_operation_id is not None
                else None
            )
            now = datetime.now(UTC)
            try:
                _validate_operation_binding(operation, payment)
                if operation.operation_type == PaymentProviderOperationType.REFUND:
                    if refund is None or capture is None:
                        raise ConflictError(
                            "refund_binding_missing", "Refund binding is unavailable"
                        )
                    _validate_refund_operation_binding(operation, payment, refund, capture)
            except ConflictError:
                await self._security_review(
                    operation,
                    payment,
                    now,
                    code="reconciliation_binding_invalid",
                    event="payment_reconciliation_failed",
                    refund=refund,
                )
                return
            if not _strict_match(candidate, claim):
                await self._security_review(
                    operation,
                    payment,
                    now,
                    code="reconciliation_provider_mismatch",
                    event="payment_reconciliation_failed",
                    refund=refund,
                )
                return
            if (
                operation.provider_operation_id is not None
                and operation.provider_operation_id != candidate.provider_operation_id
            ):
                await self._security_review(
                    operation,
                    payment,
                    now,
                    code="reconciliation_provider_uid_conflict",
                    event="payment_reconciliation_failed",
                    refund=refund,
                )
                return

            operation.provider_operation_id = candidate.provider_operation_id
            operation.provider_status = candidate.status.value.lower()
            operation.last_reconciled_at = now
            operation.reconciliation_error_code = None
            # A uniquely identified provider transaction now owns the outcome. Never POST it again.
            operation.available_at = None
            operation.lease_expires_at = None
            operation.claim_token = None
            if candidate.status == ProviderOperationState.SUCCESSFUL:
                operation.status = PaymentProviderOperationStatus.SUCCEEDED
                operation.completed_at = now
                self._resolve_reconciliation(operation, now)
                try:
                    PaymentStateMachine.reconcile_settlement_success(
                        payment,
                        operation_type=operation.operation_type,
                        db=self.db,
                    )
                except ConflictError:
                    # Provider truth is durable, but unrelated review causes remain untouched.
                    pass
                if refund is not None:
                    refund.status = RefundStatus.SUCCEEDED
                    refund.provider_refund_id = candidate.provider_operation_id
                    refund.updated_at = now
                event = (
                    "payment_refund_reconciliation_succeeded"
                    if refund is not None
                    else "payment_reconciliation_succeeded"
                )
            elif candidate.status == ProviderOperationState.FAILED:
                operation.status = PaymentProviderOperationStatus.FAILED
                operation.completed_at = now
                operation.last_error_code = "provider_operation_failed"
                self._resolve_reconciliation(operation, now)
                self._move_payment_to_review(
                    payment,
                    code=(
                        "capture_rejected_after_service_delivery"
                        if operation.operation_type == PaymentProviderOperationType.CAPTURE
                        else (
                            "authorization_void_rejected"
                            if operation.operation_type == PaymentProviderOperationType.VOID
                            else "refund_provider_rejected"
                        )
                    ),
                )
                if refund is not None:
                    refund.status = RefundStatus.FAILED
                    refund.updated_at = now
                event = (
                    "payment_refund_reconciliation_failed"
                    if refund is not None
                    else "payment_reconciliation_failed"
                )
            else:
                if self._bounds_exhausted(operation, now):
                    await self._exhaust(
                        operation,
                        payment,
                        now,
                        code="reconciliation_horizon_exhausted",
                        refund=refund,
                    )
                    return
                self._schedule(operation, now, code="provider_operation_incomplete")
                if refund is not None:
                    refund.status = RefundStatus.UNKNOWN
                    refund.updated_at = now
                event = "payment_reconciliation_pending"
            from app.modules.wash_sessions.top_up_service import (
                synchronize_top_up_with_payment,
            )

            await synchronize_top_up_with_payment(self.db, payment)
            add_audit(
                self.db,
                event_type=event,
                entity_type="payment_provider_operation",
                entity_id=operation.id,
                actor_user_id=payment.user_id,
                data=_audit_data(operation),
            )

    async def _finalize_pending(self, claim: ReconciliationClaim, *, code: str, event: str) -> None:
        async with self.db.begin():
            operation, payment = await self._locked_claim(claim)
            if operation is None or payment is None:
                return
            refund = (
                await self.db.scalar(
                    select(Refund).where(Refund.id == operation.refund_id).with_for_update()
                )
                if operation.operation_type == PaymentProviderOperationType.REFUND
                else None
            )
            now = datetime.now(UTC)
            operation.last_reconciled_at = now
            if self._bounds_exhausted(operation, now):
                await self._exhaust(
                    operation,
                    payment,
                    now,
                    code="reconciliation_horizon_exhausted",
                    refund=refund,
                )
                return
            self._schedule(operation, now, code=code)
            if refund is not None:
                refund.status = RefundStatus.UNKNOWN
                refund.updated_at = now
            add_audit(
                self.db,
                event_type=f"payment_reconciliation_{event}",
                entity_type="payment_provider_operation",
                entity_id=operation.id,
                actor_user_id=payment.user_id,
                data=_audit_data(operation),
            )

    async def _finalize_mismatch(
        self,
        claim: ReconciliationClaim,
        *,
        code: str,
        event: str = "payment_reconciliation_failed",
    ) -> None:
        async with self.db.begin():
            operation, payment = await self._locked_claim(claim)
            if operation is None or payment is None:
                return
            refund = (
                await self.db.scalar(
                    select(Refund).where(Refund.id == operation.refund_id).with_for_update()
                )
                if operation.operation_type == PaymentProviderOperationType.REFUND
                else None
            )
            await self._security_review(
                operation,
                payment,
                datetime.now(UTC),
                code=code,
                event=(
                    "payment_refund_reconciliation_failed"
                    if refund is not None and event == "payment_reconciliation_failed"
                    else event
                ),
                refund=refund,
            )

    async def _locked_claim(
        self, claim: ReconciliationClaim
    ) -> tuple[PaymentProviderOperation | None, PaymentTransaction | None]:
        operation = await self.db.scalar(
            select(PaymentProviderOperation)
            .where(PaymentProviderOperation.id == claim.operation_id)
            .with_for_update()
        )
        payment = await self.db.scalar(
            select(PaymentTransaction)
            .where(PaymentTransaction.id == claim.payment_id)
            .with_for_update()
        )
        if (
            operation is None
            or payment is None
            or operation.status != PaymentProviderOperationStatus.UNKNOWN
            or operation.reconciliation_status != PaymentReconciliationStatus.PROCESSING
            or operation.reconciliation_claim_token != claim.claim_token
        ):
            logger.warning(
                "payment_reconciliation_stale_finalize_ignored",
                provider_operation_db_id=str(claim.operation_id),
            )
            return None, None
        return operation, payment

    def _schedule(self, operation: PaymentProviderOperation, now: datetime, *, code: str) -> None:
        operation.reconciliation_status = PaymentReconciliationStatus.PENDING
        operation.next_reconciliation_at = now + self._retry_delay(operation)
        operation.reconciliation_lease_expires_at = None
        operation.reconciliation_claim_token = None
        operation.reconciliation_error_code = code
        operation.updated_at = now

    @staticmethod
    def _resolve_reconciliation(operation: PaymentProviderOperation, now: datetime) -> None:
        operation.reconciliation_status = PaymentReconciliationStatus.RESOLVED
        operation.next_reconciliation_at = None
        operation.reconciliation_lease_expires_at = None
        operation.reconciliation_claim_token = None
        operation.reconciliation_error_code = None
        operation.available_at = None
        operation.lease_expires_at = None
        operation.claim_token = None
        operation.updated_at = now

    async def _security_review(
        self,
        operation: PaymentProviderOperation,
        payment: PaymentTransaction,
        now: datetime,
        *,
        code: str,
        event: str,
        refund: Refund | None = None,
    ) -> None:
        operation.reconciliation_status = PaymentReconciliationStatus.EXHAUSTED
        operation.next_reconciliation_at = None
        operation.reconciliation_lease_expires_at = None
        operation.reconciliation_claim_token = None
        operation.reconciliation_error_code = code
        operation.last_reconciled_at = now
        operation.updated_at = now
        if refund is not None:
            refund.status = RefundStatus.MANUAL_REVIEW
            refund.updated_at = now
        self._move_payment_to_review(payment, code="settlement_reconciliation_mismatch")
        from app.modules.wash_sessions.top_up_service import synchronize_top_up_with_payment

        await synchronize_top_up_with_payment(self.db, payment)
        add_audit(
            self.db,
            event_type=event,
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id,
            data=_audit_data(operation),
        )

    async def _exhaust(
        self,
        operation: PaymentProviderOperation,
        payment: PaymentTransaction | None,
        now: datetime,
        *,
        code: str,
        refund: Refund | None = None,
    ) -> None:
        operation.reconciliation_status = PaymentReconciliationStatus.EXHAUSTED
        operation.next_reconciliation_at = None
        operation.reconciliation_lease_expires_at = None
        operation.reconciliation_claim_token = None
        operation.reconciliation_error_code = code
        operation.last_reconciled_at = now
        operation.updated_at = now
        if refund is not None:
            refund.status = RefundStatus.MANUAL_REVIEW
            refund.updated_at = now
        if payment is not None:
            self._move_payment_to_review(payment, code="settlement_reconciliation_exhausted")
            from app.modules.wash_sessions.top_up_service import synchronize_top_up_with_payment

            await synchronize_top_up_with_payment(self.db, payment)
        add_audit(
            self.db,
            event_type=(
                "payment_refund_reconciliation_exhausted"
                if refund is not None
                else "payment_reconciliation_exhausted"
            ),
            entity_type="payment_provider_operation",
            entity_id=operation.id,
            actor_user_id=payment.user_id if payment is not None else None,
            data=_audit_data(operation),
        )

    def _move_payment_to_review(self, payment: PaymentTransaction, *, code: str) -> None:
        if payment.status in {
            PaymentStatus.CAPTURE_PENDING,
            PaymentStatus.CANCEL_PENDING,
            PaymentStatus.REFUND_PENDING,
        }:
            PaymentStateMachine.transition(
                payment,
                expected_status=payment.status,
                new_status=PaymentStatus.MANUAL_REVIEW,
                db=self.db,
                failure_code=code,
                failure_message="Payment settlement requires support review",
            )
        elif (
            payment.status == PaymentStatus.MANUAL_REVIEW
            and payment.failure_code in SETTLEMENT_REPAIRABLE_REVIEW_CODES
        ):
            payment.failure_code = code
            payment.failure_message = "Payment settlement requires support review"
            payment.updated_at = datetime.now(UTC)

    def _bounds_exhausted(self, operation: PaymentProviderOperation, now: datetime) -> bool:
        if (
            operation.reconciliation_attempt_count
            >= self.settings.payment_reconciliation_max_attempts
        ):
            return True
        started = operation.reconciliation_started_at or operation.unknown_since
        return bool(
            started is not None
            and (now - started).total_seconds()
            >= self.settings.payment_reconciliation_max_age_seconds
        )

    def _retry_delay(self, operation: PaymentProviderOperation) -> timedelta:
        exponential = self.settings.payment_reconciliation_base_backoff_seconds * (
            2 ** max(operation.reconciliation_attempt_count - 1, 0)
        )
        bounded = min(exponential, self.settings.payment_reconciliation_max_backoff_seconds)
        jitter = operation.id.int % max(bounded // 4 + 1, 1)
        return timedelta(
            seconds=min(bounded + jitter, self.settings.payment_reconciliation_max_backoff_seconds)
        )


def _strict_match(candidate: ProviderOperationTransaction, claim: ReconciliationClaim) -> bool:
    expected_type = claim.operation_type.value.lower()
    return (
        candidate.operation_type == expected_type
        and candidate.tracking_id == claim.tracking_id
        and candidate.parent_uid == claim.parent_provider_transaction_id
        and candidate.amount_minor == claim.amount_minor
        and candidate.currency == claim.currency
        and candidate.test is True
        and (candidate.merchant_id is None or candidate.merchant_id == claim.merchant_id)
        and (
            claim.provider_operation_id is None
            or candidate.provider_operation_id == claim.provider_operation_id
        )
    )


def _audit_data(operation: PaymentProviderOperation) -> dict[str, object]:
    return {
        "payment_id": str(operation.payment_id),
        "provider_operation_db_id": str(operation.id),
        "provider_operation_id": operation.provider_operation_id,
        "provider_account_id": str(operation.provider_account_id),
        "refund_id": str(operation.refund_id) if operation.refund_id is not None else None,
        "operation_type": operation.operation_type.value,
        "capture_provider_uid": operation.parent_provider_transaction_id,
        "provider_tracking_id": operation.provider_tracking_id,
        "reconciliation_attempt": operation.reconciliation_attempt_count,
        "reconciliation_result": operation.reconciliation_status.value,
        "reconciliation_error_code": operation.reconciliation_error_code,
        "request_id": operation.request_id,
    }

"""Continuously advance durable fake-provider work for local development.

This process is intentionally narrower than the production worker architecture.  It
exists so a developer can complete the browser-based fake payment flows without
manually invoking the three one-shot processors after every authorization.
"""

import argparse
import asyncio
import signal
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

import app.db.models  # noqa: F401
from app.core.config import AppEnvironment, PaymentProviderMode, Settings, get_settings
from app.core.database import SessionFactory
from app.integrations.equipment.base import EquipmentProvider
from app.integrations.equipment.fake import FakeEquipmentProvider
from app.modules.equipment.processor import process_available_commands
from app.modules.payment_accounts.credentials import (
    PaymentCredentialResolver,
    get_payment_credential_resolver,
)
from app.modules.payments.provider_operations import PaymentSettlementProcessor
from app.modules.payments.reconciliation import PaymentReconciliationProcessor

SessionFactoryCallable = Callable[[], AbstractAsyncContextManager[AsyncSession]]


@dataclass(frozen=True)
class LocalWorkerIteration:
    equipment_commands: int
    settlement_operations: int
    reconciliation_operations: int

    @property
    def processed(self) -> int:
        return self.equipment_commands + self.settlement_operations + self.reconciliation_operations


def ensure_local_fake_worker_allowed(settings: Settings) -> None:
    """Refuse to touch queues unless every safety boundary is explicitly local/fake."""

    if settings.env != AppEnvironment.DEVELOPMENT:
        raise RuntimeError("Local fake workers require APP_ENV=development")
    if (
        settings.payment_provider != "fake"
        or settings.payment_provider_mode != PaymentProviderMode.SANDBOX
        or not settings.allow_fake_payment_provider
    ):
        raise RuntimeError("Local fake workers require the enabled fake sandbox payment provider")
    if settings.equipment_provider != "fake":
        raise RuntimeError("Local fake workers require BACKEND_EQUIPMENT_PROVIDER=fake")


async def run_worker_iteration(
    *,
    settings: Settings,
    equipment_provider: EquipmentProvider,
    credential_resolver: PaymentCredentialResolver,
    session_factory: SessionFactoryCallable = SessionFactory,
) -> LocalWorkerIteration:
    """Process bounded equipment, settlement, and reconciliation batches once."""

    ensure_local_fake_worker_allowed(settings)

    equipment_count = 0
    settlement_count = 0
    reconciliation_count = 0
    try:
        async with session_factory() as db:
            equipment_count = await process_available_commands(
                db,
                equipment_provider=equipment_provider,
                limit=settings.payment_settlement_batch_size,
                newest_first=True,
            )
    except Exception as exc:  # noqa: BLE001 - development loop must survive poisoned work
        error_code = getattr(exc, "code", "unclassified")
        print(
            "Local fake worker phase failed "
            f"phase=equipment error_type={type(exc).__name__} error_code={error_code}"
        )
    try:
        async with session_factory() as db:
            settlement_count = await PaymentSettlementProcessor(
                db,
                credential_resolver=credential_resolver,
                settings=settings,
            ).process_available()
    except Exception as exc:  # noqa: BLE001 - keep independent durable phases available
        print(f"Local fake worker phase failed phase=settlement error_type={type(exc).__name__}")
    try:
        async with session_factory() as db:
            reconciliation_count = await PaymentReconciliationProcessor(
                db,
                credential_resolver=credential_resolver,
                settings=settings,
            ).process_available()
    except Exception as exc:  # noqa: BLE001 - keep independent durable phases available
        print(
            f"Local fake worker phase failed phase=reconciliation error_type={type(exc).__name__}"
        )

    return LocalWorkerIteration(
        equipment_commands=equipment_count,
        settlement_operations=settlement_count,
        reconciliation_operations=reconciliation_count,
    )


async def _wait_for_stop(stop_event: asyncio.Event, interval_seconds: float) -> None:
    try:
        await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
    except TimeoutError:
        pass


async def run_worker_loop(
    *,
    settings: Settings,
    interval_seconds: float,
    once: bool = False,
    stop_event: asyncio.Event | None = None,
    session_factory: SessionFactoryCallable = SessionFactory,
) -> None:
    ensure_local_fake_worker_allowed(settings)
    if not 0.1 <= interval_seconds <= 60:
        raise ValueError("Worker interval must be between 0.1 and 60 seconds")

    stopping = stop_event or asyncio.Event()
    equipment_provider = FakeEquipmentProvider()
    credential_resolver = get_payment_credential_resolver(settings)
    print(f"Local fake worker started (equipment=fake payment=fake interval={interval_seconds:g}s)")
    while not stopping.is_set():
        result = await run_worker_iteration(
            settings=settings,
            equipment_provider=equipment_provider,
            credential_resolver=credential_resolver,
            session_factory=session_factory,
        )
        if result.processed:
            print(
                "Local fake worker processed "
                f"equipment={result.equipment_commands} "
                f"settlement={result.settlement_operations} "
                f"reconciliation={result.reconciliation_operations}"
            )
        if once:
            break
        await _wait_for_stop(stopping, interval_seconds)
    print("Local fake worker stopped")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Continuously process development-only fake equipment and payment work"
    )
    parser.add_argument(
        "--interval-seconds",
        type=float,
        default=1.0,
        help="Idle delay between bounded processing iterations (default: 1)",
    )
    parser.add_argument("--once", action="store_true", help="Process one combined iteration")
    return parser.parse_args()


def _install_signal_handlers(stop_event: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signal_name, stop_event.set)
        except NotImplementedError:  # pragma: no cover - Windows host fallback
            pass


async def async_main() -> None:
    args = parse_args()
    stop_event = asyncio.Event()
    _install_signal_handlers(stop_event)
    await run_worker_loop(
        settings=get_settings(),
        interval_seconds=args.interval_seconds,
        once=args.once,
        stop_event=stop_event,
    )


def main() -> None:
    asyncio.run(async_main())


if __name__ == "__main__":
    main()

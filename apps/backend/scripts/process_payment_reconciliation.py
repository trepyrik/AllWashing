import argparse
import asyncio

import app.db.models  # noqa: F401
from app.core.database import SessionFactory
from app.modules.payment_accounts.credentials import get_payment_credential_resolver
from app.modules.payments.reconciliation import PaymentReconciliationProcessor


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconcile unresolved payment settlement operations"
    )
    parser.add_argument("--once", action="store_true", help="Process one eligible operation")
    parser.add_argument("--batch-size", type=int, help="Maximum operations to process")
    return parser.parse_args()


async def run(*, once: bool, batch_size: int | None) -> int:
    if batch_size is not None and batch_size < 1:
        raise ValueError("--batch-size must be positive")
    async with SessionFactory() as db:
        processor = PaymentReconciliationProcessor(
            db,
            credential_resolver=get_payment_credential_resolver(),
        )
        if once:
            return int(await processor.process_next())
        return await processor.process_available(limit=batch_size)


def main() -> None:
    args = parse_args()
    count = asyncio.run(run(once=args.once, batch_size=args.batch_size))
    print(f"Processed {count} payment reconciliation operation(s)")


if __name__ == "__main__":
    main()

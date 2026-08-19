import os

from app.db import models as _models  # noqa: F401

os.environ.setdefault("BACKEND_SECRET_KEY", "test-secret-key-that-is-at-least-32-characters")
os.environ.setdefault("BACKEND_DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("BACKEND_REDIS_URL", "redis://localhost:6379/15")
os.environ.setdefault(
    "BACKEND_FAKE_PAYMENT_WEBHOOK_SECRET",
    "test-only-fake-payment-webhook-secret",
)

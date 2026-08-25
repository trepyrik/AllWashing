from typing import cast
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.users.models import User


async def get_user_by_id(db: AsyncSession, user_id: UUID) -> User | None:
    return cast(User | None, await db.scalar(select(User).where(User.id == user_id)))


async def get_user_by_phone(db: AsyncSession, phone: str) -> User | None:
    return cast(User | None, await db.scalar(select(User).where(User.phone == phone)))


async def get_user_by_username(db: AsyncSession, username_normalized: str) -> User | None:
    return cast(
        User | None,
        await db.scalar(select(User).where(User.username_normalized == username_normalized)),
    )


async def get_user_by_email(db: AsyncSession, email_normalized: str) -> User | None:
    return cast(
        User | None,
        await db.scalar(select(User).where(User.email_normalized == email_normalized)),
    )


async def get_user_by_identifier(db: AsyncSession, normalized: str) -> User | None:
    return cast(
        User | None,
        await db.scalar(
            select(User).where(
                or_(
                    User.username_normalized == normalized,
                    User.email_normalized == normalized,
                    User.phone == normalized,
                )
            )
        ),
    )


async def get_or_create_user(db: AsyncSession, phone: str) -> User:
    user = await get_user_by_phone(db, phone)
    if user is not None:
        return user
    user = User(phone=phone)
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user

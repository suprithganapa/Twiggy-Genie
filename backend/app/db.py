import ssl
from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from .config import DATABASE_SSL, settings

# Connections are renewed after four minutes: a serverless database drops idle ones after five.
engine = create_async_engine(
    settings.database_url, pool_size=15, max_overflow=15, pool_pre_ping=True, pool_recycle=240,
    connect_args={"ssl": ssl.create_default_context() if DATABASE_SSL == "verify" else DATABASE_SSL} if DATABASE_SSL else {})
Session = async_sessionmaker(engine, expire_on_commit=False)


async def get_db() -> AsyncIterator[AsyncSession]:
    async with Session() as session:
        yield session

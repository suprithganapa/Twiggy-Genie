import asyncio

import asyncpg
from alembic import context
from sqlalchemy.exc import DBAPIError

from app.db import engine
from app.models import Base


def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        connection.exec_driver_sql("select pg_advisory_xact_lock(7460)")
        context.run_migrations()


async def until_ready(engine, seconds=90):
    """On a first deployment the database, or its private address, can appear a little after this container."""
    for left in range(seconds // 3, -1, -1):
        try:
            async with engine.connect():
                return
        except (OSError, asyncpg.CannotConnectNowError, asyncpg.ConnectionDoesNotExistError, DBAPIError) as e:
            cause = getattr(e, "orig", None) or e
            if not left or "InvalidPassword" in type(cause).__name__ + str(cause) or "password auth" in str(cause):
                raise
            print(f"Waiting for the database ({type(cause).__name__})", flush=True)
            await asyncio.sleep(3)


async def main():
    await until_ready(engine)
    async with engine.connect() as connection:
        await connection.run_sync(run)
        await connection.commit()
    await engine.dispose()


asyncio.run(main())

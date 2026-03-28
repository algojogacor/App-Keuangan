"""
MongoDB connection — Motor async driver.
Connection pool capped at 5 (see §10 of ARCHITECTURE.md: 512MB RAM constraint).
"""
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from app.config import settings

_client: AsyncIOMotorClient | None = None


def get_client() -> AsyncIOMotorClient:
    global _client
    if _client is None:
        _client = AsyncIOMotorClient(
            settings.MONGODB_URI,
            maxPoolSize=5,        # § RAM constraint: cap connection pool
            minPoolSize=1,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=10000,
        )
    return _client


def get_db() -> AsyncIOMotorDatabase:
    return get_client()[settings.MONGODB_DB_NAME]


async def close_connection() -> None:
    global _client
    if _client:
        _client.close()
        _client = None

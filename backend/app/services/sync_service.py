"""
LWW (Last-Write-Wins) Sync Service.
See ARCHITECTURE.md §5.1 for the full conflict resolution algorithm.
"""
from datetime import datetime, timezone
from typing import Any
from motor.motor_asyncio import AsyncIOMotorCollection


def _parse_iso(ts: str | None) -> datetime:
    """Parse ISO 8601 string to UTC-aware datetime. Falls back to epoch on None/invalid."""
    if not ts:
        return datetime.fromtimestamp(0, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, AttributeError):
        return datetime.fromtimestamp(0, tz=timezone.utc)


async def upsert_with_lww(
    entity: dict,
    collection: AsyncIOMotorCollection,
    user_id: str,
) -> dict:
    """
    Upsert an entity using Last-Write-Wins conflict resolution.

    Rules:
    - If no existing record: INSERT. Status = 'created'.
    - If existing and client.updated_at >= server.updated_at: REPLACE. Status = 'accepted'.
    - If existing and client.updated_at < server.updated_at: REJECT. Return server version. Status = 'rejected'.

    Security: Always enforce user_id matches to prevent cross-user writes.
    """
    entity_id = entity.get("_id") or entity.get("id")
    if not entity_id:
        return {"status": "error", "detail": "Entity missing _id field"}

    # Security: ensure user_id on the document matches the authenticated user
    if entity.get("user_id") != user_id:
        return {"status": "error", "detail": "user_id mismatch"}

    existing = await collection.find_one({"_id": entity_id})

    if existing is None:
        await collection.insert_one(entity)
        return {"status": "created", "id": entity_id}

    # LWW comparison
    client_ts = _parse_iso(entity.get("updated_at"))
    server_ts = existing.get("updated_at")
    if isinstance(server_ts, str):
        server_ts = _parse_iso(server_ts)
    elif isinstance(server_ts, datetime) and server_ts.tzinfo is None:
        server_ts = server_ts.replace(tzinfo=timezone.utc)
    elif not isinstance(server_ts, datetime):
        server_ts = datetime.fromtimestamp(0, tz=timezone.utc)

    if client_ts >= server_ts:
        # Client wins — replace server record
        await collection.replace_one({"_id": entity_id}, entity, upsert=True)
        return {"status": "accepted", "id": entity_id}
    else:
        # Server wins — return canonical server record to client
        server_record = _mongo_to_client(existing)
        return {"status": "rejected", "id": entity_id, "server_record": server_record}


def _mongo_to_client(doc: dict) -> dict:
    """Convert MongoDB document to client-safe dict (Decimal128 → int, _id → id)."""
    from bson import Decimal128
    result = {}
    for k, v in doc.items():
        if isinstance(v, Decimal128):
            result[k] = int(v.to_decimal())
        elif isinstance(v, list):
            result[k] = [
                {
                    sk: int(sv.to_decimal()) if isinstance(sv, Decimal128) else sv
                    for sk, sv in item.items()
                }
                if isinstance(item, dict) else item
                for item in v
            ]
        elif isinstance(v, datetime):
            result[k] = v.isoformat()
        else:
            result[k] = v
    # Rename _id → id
    if "_id" in result:
        result["id"] = result.pop("_id")
    return result

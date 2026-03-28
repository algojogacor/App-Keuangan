"""
Sync router — /api/v1/sync
Handles batch upsert (LWW) and initial pull (paginated).
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from app.auth.jwt_guard import get_current_user
from app.db.mongodb import get_db
from app.models.transaction import TransactionSyncModel, AccountSyncModel, CategorySyncModel
from app.services.sync_service import upsert_with_lww

router = APIRouter(prefix="/sync", tags=["sync"])

# ─── Batch Upsert ────────────────────────────────────────────────────────────

class BatchSyncRequest(BaseModel):
    transactions: list[TransactionSyncModel] = []
    accounts:     list[AccountSyncModel]     = []
    categories:   list[CategorySyncModel]    = []

    model_config = {"arbitrary_types_allowed": True}


class SyncResult(BaseModel):
    id: str
    entity_type: str
    status: str  # 'created' | 'accepted' | 'rejected' | 'error'
    server_record: dict | None = None
    detail: str | None = None


@router.post("/batch", response_model=list[SyncResult])
async def sync_batch(
    body: BatchSyncRequest,
    user: dict = Depends(get_current_user),
):
    """
    LWW batch upsert. Processes up to 50 items per entity type (150 total).
    Returns per-item results so client can reconcile.
    """
    user_id = user["user_id"]
    db = get_db()
    results: list[SyncResult] = []

    # Hard limit per batch to protect server memory
    MAX_PER_TYPE = 50
    if (
        len(body.transactions) > MAX_PER_TYPE
        or len(body.accounts) > MAX_PER_TYPE
        or len(body.categories) > MAX_PER_TYPE
    ):
        raise HTTPException(status_code=400, detail=f"Batch exceeds {MAX_PER_TYPE} items per type")

    for tx in body.transactions:
        r = await upsert_with_lww(tx.to_mongo_doc(), db["transactions"], user_id)
        results.append(SyncResult(id=tx.id, entity_type="transaction", **r))

    for acc in body.accounts:
        r = await upsert_with_lww(acc.to_mongo_doc(), db["accounts"], user_id)
        results.append(SyncResult(id=acc.id, entity_type="account", **r))

    for cat in body.categories:
        r = await upsert_with_lww(cat.to_mongo_doc(), db["categories"], user_id)
        results.append(SyncResult(id=cat.id, entity_type="category", **r))

    return results


# ─── Initial Pull (paginated) ─────────────────────────────────────────────────

class FullSyncResponse(BaseModel):
    data: list[dict]
    next_cursor: str | None
    total_count: int
    page_count: int


@router.get("/full", response_model=FullSyncResponse)
async def sync_full(
    type: str = "transactions",
    limit: int = 500,
    cursor: str | None = None,
    days: int | None = None,
    user: dict = Depends(get_current_user),
):
    """
    Paginated initial pull for fresh-device sync.
    Cursor-based pagination using MongoDB _id.
    See ARCHITECTURE.md §5.3 for the client hydration algorithm.
    """
    if type not in ("transactions", "accounts", "categories", "budget_rules"):
        raise HTTPException(status_code=400, detail=f"Unknown entity type: {type}")

    if limit > 500:
        raise HTTPException(status_code=400, detail="limit must be ≤ 500")

    user_id = user["user_id"]
    db = get_db()
    collection = db[type]

    # Build query
    query: dict = {"user_id": user_id}

    # Date filter (transactions only, recent-first phase)
    if type == "transactions" and days is not None:
        from datetime import datetime, timedelta, timezone
        since = (datetime.now(tz=timezone.utc) - timedelta(days=days)).isoformat()
        query["created_at"] = {"$gte": since}

    # Cursor pagination
    if cursor:
        query["_id"] = {"$gt": cursor}

    total_count = await collection.count_documents({"user_id": user_id})

    docs = await collection.find(query).sort("_id", 1).limit(limit).to_list(length=limit)

    # Convert Decimal128 → int, _id → id for client
    from app.services.sync_service import _mongo_to_client
    client_docs = [_mongo_to_client(doc) for doc in docs]

    next_cursor = client_docs[-1]["id"] if len(client_docs) == limit else None
    import math
    page_count = math.ceil(total_count / limit) if total_count else 0

    return FullSyncResponse(
        data=client_docs,
        next_cursor=next_cursor,
        total_count=total_count,
        page_count=page_count,
    )

"""
Exchange rates router — proxies Frankfurter API (ECB data, no API key).
Caches results in MongoDB for 1 hour to avoid repeated external calls.
"""
import httpx
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, HTTPException
from app.db.mongodb import get_db

router = APIRouter(prefix="/rates", tags=["rates"])

FRANKFURTER_URL = "https://api.frankfurter.app/latest"
CACHE_TTL_SECONDS = 3600  # 1 hour


@router.get("")
async def get_rates(base: str = "IDR"):
    """
    Returns exchange rates with IDR as the base currency.
    Uses MongoDB as an hourly cache. Falls back to stale cache if Frankfurter is unreachable.
    """
    db = get_db()
    cache_id = f"rates_{base}"

    # Try cache first
    cached = await db["exchange_rates_cache"].find_one({"_id": cache_id})
    now = datetime.now(tz=timezone.utc)

    if cached:
        valid_until = cached.get("valid_until")
        if isinstance(valid_until, str):
            valid_until = datetime.fromisoformat(valid_until.replace("Z", "+00:00"))
        if valid_until and valid_until.replace(tzinfo=timezone.utc if valid_until.tzinfo is None else valid_until.tzinfo) > now:
            # Cache is still fresh
            return {
                "base": cached["base"],
                "rates": cached["rates"],
                "fetched_at": cached["fetched_at"],
                "source": "cache",
            }

    # Fetch from Frankfurter
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(FRANKFURTER_URL, params={"base": base})
            resp.raise_for_status()
            data = resp.json()
    except (httpx.HTTPError, Exception) as exc:
        # Frankfurter is down — return stale cache if available
        if cached:
            return {
                "base": cached["base"],
                "rates": cached["rates"],
                "fetched_at": cached["fetched_at"],
                "source": "stale_cache",
            }
        raise HTTPException(status_code=503, detail=f"Exchange rate service unavailable: {exc}")

    fetched_at   = now.isoformat()
    valid_until  = (now + timedelta(seconds=CACHE_TTL_SECONDS)).isoformat()

    # Upsert cache
    await db["exchange_rates_cache"].replace_one(
        {"_id": cache_id},
        {
            "_id":        cache_id,
            "base":       data["base"],
            "rates":      data["rates"],
            "fetched_at": fetched_at,
            "valid_until": valid_until,
        },
        upsert=True,
    )

    return {
        "base":       data["base"],
        "rates":      data["rates"],
        "fetched_at": fetched_at,
        "source":     "live",
    }

"""
FastAPI JWT guard — decodes NextAuth.js tokens (HS256 with shared NEXTAUTH_SECRET).
See ARCHITECTURE.md §8.3 for the full explanation of this cross-service auth strategy.
"""
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from app.config import settings

bearer_scheme = HTTPBearer(auto_error=True)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
) -> dict:
    """
    Decode and verify the NextAuth.js JWT.
    - Algorithm: HS256 (NextAuth default for JWT strategy with NEXTAUTH_SECRET)
    - Shared secret: NEXTAUTH_SECRET env var (same in frontend + backend)
    - 'aud' claim is NOT verified — NextAuth v5 omits it by default
    """
    token = credentials.credentials
    try:
        payload = jwt.decode(
            token,
            settings.NEXTAUTH_SECRET,
            algorithms=["HS256"],
            options={"verify_aud": False},
        )
        user_id: str | None = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid token: missing sub claim",
            )
        return {"user_id": user_id, "email": payload.get("email", "")}

    except JWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token validation failed: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

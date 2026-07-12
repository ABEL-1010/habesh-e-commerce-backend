"""Session validation against the Better Auth service.

Better Auth (a TypeScript library) runs inside the Next.js frontend and
owns the auth database. This module is the FastAPI counterpart of a
Nest-style AuthGuard: it forwards the request's cookies to
GET {AUTH_SERVICE_URL}/api/auth/get-session and yields the signed-in
user, so routes can depend on `CurrentUser` / `require_roles(...)`.
"""

from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request

from app.config import settings

_UNAUTHORIZED = HTTPException(
    401, "Your session is missing or has expired. Please sign in again."
)


async def get_current_user(request: Request) -> dict:
    cookie = request.headers.get("cookie")
    if not cookie:
        raise _UNAUTHORIZED

    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            res = await client.get(
                f"{settings.AUTH_SERVICE_URL}/api/auth/get-session",
                headers={"cookie": cookie},
            )
    except httpx.HTTPError:
        raise HTTPException(503, "Auth service is unreachable.")

    if res.status_code != 200:
        raise _UNAUTHORIZED

    session = res.json()
    if not session or not session.get("user"):
        raise _UNAUTHORIZED
    return session["user"]


CurrentUser = Annotated[dict, Depends(get_current_user)]


def require_roles(*roles: str):
    """Dependency factory: require_roles("admin"), require_roles("tailor", "admin")."""

    async def checker(user: CurrentUser) -> dict:
        if (user.get("role") or "user") not in roles:
            raise HTTPException(403, "You don't have permission to do this.")
        return user

    return Depends(checker)

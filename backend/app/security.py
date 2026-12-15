"""Request authentication and abuse protection.

The endpoint calls paid LLM APIs and reads the medicine tables, so it is NOT anonymous:

  * The caller must send the Supabase access token of a signed-in user (Authorization: Bearer ...).
  * The token is validated by Supabase itself: a profiles query is made with it, and PostgREST checks
    the signature and expiry. This service never sees or needs the JWT secret.
  * All later database reads use that same token, so Row Level Security applies to every query.
  * A per-user sliding-window limit keeps a signed-in user from running up the LLM bill.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict, deque
from dataclasses import dataclass

from fastapi import HTTPException, Request

from .repository import AuthError, SupabaseRepository, UpstreamError

_JWT_SHAPE = re.compile(r"^[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}$")


class SlidingWindowLimiter:
    def __init__(self, limit: int, window_s: float = 60.0):
        self._limit, self._window = limit, window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self._window:
            q.popleft()
        if len(q) >= self._limit:
            retry = max(1, int(self._window - (now - q[0])))
            raise HTTPException(
                status_code=429,
                detail="Too many requests. Please wait a moment and try again.",
                headers={"Retry-After": str(retry)},
            )
        q.append(now)


@dataclass
class RequestContext:
    repo: SupabaseRepository
    user_id: str


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not _JWT_SHAPE.match(token) or len(token) > 4096:
        raise HTTPException(status_code=401, detail="Sign in to use this feature.")
    return token


async def authenticate(request: Request) -> RequestContext:
    state = request.app.state
    token = bearer_token(request)
    repo = SupabaseRepository(
        state.http, state.settings.supabase_url, state.settings.supabase_publishable_key, token
    )
    try:
        user_id = await repo.validate_session()
    except AuthError:
        raise HTTPException(status_code=401, detail="Your session is not valid. Please sign in again.") from None
    except UpstreamError:
        raise HTTPException(status_code=502, detail="The medicine database is temporarily unavailable.") from None
    state.limiter.check(user_id)
    return RequestContext(repo=repo, user_id=user_id)

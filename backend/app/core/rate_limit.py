"""Small, process-local request limits based on the socket peer address."""

from collections import deque
from collections.abc import Callable
from threading import Lock
from time import monotonic

from fastapi import Depends, HTTPException, Request, status


class InMemoryRateLimiter:
    """Fixed-window-like sliding limits shared by requests in one process."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._requests: dict[tuple[str, str], deque[float]] = {}

    def clear(self) -> None:
        """Clear buckets; intended for isolated tests and process maintenance."""

        with self._lock:
            self._requests.clear()

    def consume(
        self,
        bucket: str,
        identity: str,
        *,
        maximum: int,
        window_seconds: int,
    ) -> int | None:
        """Record a request or return a bounded Retry-After delay."""

        now = monotonic()
        cutoff = now - window_seconds
        key = (bucket, identity)
        with self._lock:
            # Expire old keys opportunistically so arbitrary peer addresses do
            # not grow this process-local map without bound.
            if len(self._requests) > 10_000:
                for old_key, timestamps in list(self._requests.items()):
                    while timestamps and timestamps[0] <= cutoff:
                        timestamps.popleft()
                    if not timestamps:
                        self._requests.pop(old_key, None)

            timestamps = self._requests.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= maximum:
                return max(1, int(timestamps[0] + window_seconds - now + 0.999))
            timestamps.append(now)
            return None


_RATE_LIMIT_SETTINGS = {
    "login": ("login_rate_limit_max", "login_rate_limit_window_seconds"),
    "registration": (
        "registration_rate_limit_max",
        "registration_rate_limit_window_seconds",
    ),
    "ai_message": ("ai_message_rate_limit_max", "ai_message_rate_limit_window_seconds"),
}


def rate_limit_dependency(bucket: str, *, identity_dependency: Callable | None = None):
    """Build a FastAPI dependency for a configured endpoint limit."""

    if bucket not in _RATE_LIMIT_SETTINGS:
        raise ValueError("Unknown rate-limit bucket.")
    maximum_setting, window_setting = _RATE_LIMIT_SETTINGS[bucket]

    def apply_limit(request: Request, identity: str) -> None:
        settings = request.app.state.settings
        retry_after = request.app.state.rate_limiter.consume(
            bucket,
            identity,
            maximum=getattr(settings, maximum_setting),
            window_seconds=getattr(settings, window_setting),
        )
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    if identity_dependency is not None:
        def enforce_authenticated_request_limit(
            request: Request,
            principal: object = Depends(identity_dependency),
        ) -> None:
            principal_id = getattr(principal, "id", None)
            if principal_id is None:
                raise RuntimeError("The authenticated rate-limit identity is unavailable.")
            apply_limit(request, f"user:{principal_id}")

        return Depends(enforce_authenticated_request_limit)

    def enforce_request_limit(request: Request) -> None:
        # Use the socket peer only. X-Forwarded-For and similar client-supplied
        # headers are deliberately ignored.
        peer = request.client.host if request.client is not None else "unknown"
        apply_limit(request, f"peer:{peer}")

    return Depends(enforce_request_limit)

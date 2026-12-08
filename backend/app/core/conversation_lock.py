"""Per-process serialization for simultaneous sends to the same conversation."""

from collections.abc import Iterator
from contextlib import contextmanager
from _thread import LockType
from threading import Lock


class ConversationBusyError(RuntimeError):
    """Raised when a conversation already has an active message generation."""


class ConversationLockRegistry:
    """Non-blocking keyed locks that discard idle entries after each request."""

    def __init__(self) -> None:
        self._guard = Lock()
        self._entries: dict[int, tuple[LockType, int]] = {}

    @contextmanager
    def hold(self, conversation_id: int) -> Iterator[None]:
        """Hold a conversation lock or fail immediately if it is already held."""

        with self._guard:
            lock, references = self._entries.get(conversation_id, (Lock(), 0))
            self._entries[conversation_id] = (lock, references + 1)
            acquired = lock.acquire(blocking=False)
            if not acquired:
                self._release_reference(conversation_id, lock)
                raise ConversationBusyError

        try:
            yield
        finally:
            lock.release()
            with self._guard:
                self._release_reference(conversation_id, lock)

    def _release_reference(self, conversation_id: int, lock: LockType) -> None:
        current_lock, references = self._entries[conversation_id]
        if current_lock is not lock:
            return
        if references <= 1:
            self._entries.pop(conversation_id, None)
        else:
            self._entries[conversation_id] = (lock, references - 1)

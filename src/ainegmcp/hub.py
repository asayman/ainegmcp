"""In-memory event hub: one asyncio.Condition per room (ADR-003).

The hub carries no data. It only wakes long-poll waiters; they read the new
messages from the database themselves.

Each room has a version counter that `notify()` increases. Use it to avoid a
lost wakeup between "no unread messages in the DB" and "start waiting":

    since = hub.versions(rooms)        # 1. take versions first
    msgs = read unread messages        # 2. then check the database
    if not msgs:
        await hub.wait_any(rooms, since, timeout)   # 3. returns at once if a
                                                    #    message came after 1.

Room state is never removed: a reset counter would strand a waiter that
holds an old version, and one small object per room costs little.

The hub lives in one process. A move to many processes replaces this module
(Postgres LISTEN/NOTIFY or Redis pub/sub) and keeps the same interface.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Mapping


class _RoomState:
    __slots__ = ("condition", "version", "waiters")

    def __init__(self) -> None:
        self.condition = asyncio.Condition()
        self.version = 0
        self.waiters = 0


class Hub:
    def __init__(self) -> None:
        self._rooms: dict[str, _RoomState] = {}

    def _state(self, room: str) -> _RoomState:
        state = self._rooms.get(room)
        if state is None:
            state = self._rooms[room] = _RoomState()
        return state

    def version(self, room: str) -> int:
        return self._state(room).version

    def versions(self, rooms: Iterable[str]) -> dict[str, int]:
        return {room: self.version(room) for room in rooms}

    def waiters(self, room: str) -> int:
        state = self._rooms.get(room)
        return state.waiters if state else 0

    async def notify(self, room: str) -> int:
        """Wake every waiter of the room. Call it after the write is committed."""
        state = self._state(room)
        async with state.condition:
            state.version += 1
            state.condition.notify_all()
            return state.version

    async def wait(self, room: str, since: int, timeout: float) -> bool:
        """Wait until the room's version is above `since`. False on timeout."""
        state = self._state(room)
        state.waiters += 1
        try:
            async with state.condition:
                try:
                    await asyncio.wait_for(
                        state.condition.wait_for(lambda: state.version > since), timeout
                    )
                except TimeoutError:
                    return False
                return True
        finally:
            state.waiters -= 1

    async def wait_any(
        self, rooms: Iterable[str], since: Mapping[str, int], timeout: float
    ) -> set[str]:
        """Wait on several rooms. Returns the rooms that changed; empty on timeout."""
        rooms = list(dict.fromkeys(rooms))
        changed = {r for r in rooms if self.version(r) > since.get(r, 0)}
        if changed or not rooms:
            return changed
        if len(rooms) == 1:
            room = rooms[0]
            return {room} if await self.wait(room, since.get(room, 0), timeout) else set()

        tasks = {
            asyncio.create_task(self.wait(r, since.get(r, 0), timeout)): r for r in rooms
        }
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        return {r for r in rooms if self.version(r) > since.get(r, 0)}

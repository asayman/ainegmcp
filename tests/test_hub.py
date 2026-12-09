import asyncio

from ainegmcp.hub import Hub


async def _until_waiting(hub: Hub, room: str, n: int) -> None:
    for _ in range(100):
        if hub.waiters(room) == n:
            return
        await asyncio.sleep(0)
    raise AssertionError(f"expected {n} waiters, got {hub.waiters(room)}")


async def test_one_notify_wakes_both_waiters() -> None:
    hub = Hub()
    since = hub.version("r1")
    a = asyncio.create_task(hub.wait("r1", since, timeout=5))
    b = asyncio.create_task(hub.wait("r1", since, timeout=5))
    await _until_waiting(hub, "r1", 2)
    await hub.notify("r1")
    assert await asyncio.wait_for(asyncio.gather(a, b), 1) == [True, True]
    assert hub.waiters("r1") == 0


async def test_timeout_returns_false() -> None:
    hub = Hub()
    assert await hub.wait("r1", hub.version("r1"), timeout=0.01) is False
    assert hub.waiters("r1") == 0


async def test_notify_before_wait_is_not_lost() -> None:
    hub = Hub()
    since = hub.version("r1")
    await hub.notify("r1")  # message arrives between the DB check and the wait
    assert await asyncio.wait_for(hub.wait("r1", since, timeout=5), 0.1) is True


async def test_other_room_does_not_wake() -> None:
    hub = Hub()
    waiter = asyncio.create_task(hub.wait("r1", hub.version("r1"), timeout=0.05))
    await _until_waiting(hub, "r1", 1)
    await hub.notify("r2")
    assert await waiter is False


async def test_wait_any_returns_changed_room_and_cleans_up() -> None:
    hub = Hub()
    rooms = ["lobby", "r1", "r2"]
    since = hub.versions(rooms)
    task = asyncio.create_task(hub.wait_any(rooms, since, timeout=5))
    for room in rooms:
        await _until_waiting(hub, room, 1)
    await hub.notify("r2")
    assert await asyncio.wait_for(task, 1) == {"r2"}
    assert [hub.waiters(r) for r in rooms] == [0, 0, 0]


async def test_wait_any_timeout_and_early_return() -> None:
    hub = Hub()
    since = hub.versions(["a", "b"])
    assert await hub.wait_any(["a", "b"], since, timeout=0.01) == set()
    await hub.notify("a")
    assert await hub.wait_any(["a", "b"], since, timeout=5) == {"a"}
    assert await hub.wait_any([], {}, timeout=5) == set()


async def test_cancelled_wait_releases_waiter_count() -> None:
    hub = Hub()
    task = asyncio.create_task(hub.wait("r1", 0, timeout=5))
    await _until_waiting(hub, "r1", 1)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert hub.waiters("r1") == 0

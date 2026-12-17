"""The concurrency slots of the network layer."""

import threading

from builtalready.infra import net


def test_a_thread_that_holds_a_slot_does_not_take_a_second_one(monkeypatch):
    """The quota read inside a request runs under the slot of that request. With a second slot
    taken, all threads could wait for each other for ever."""
    monkeypatch.setattr(net, "CONCURRENCY", threading.BoundedSemaphore(1))

    def nested() -> None:
        with net.in_turn(), net.in_turn():
            pass

    thread = threading.Thread(target=nested, daemon=True)
    thread.start()
    thread.join(2)
    assert not thread.is_alive()
    assert net.CONCURRENCY.acquire(blocking=False)  # the slot was given back

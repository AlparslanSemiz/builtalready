"""The thread pool."""

import time

import pytest

from builtalready.infra import concurrency


def test_pool_cancels_pending_jobs_on_interrupt_and_does_not_wait():
    starting = []

    def slow(n):
        starting.append(n)
        time.sleep(1)

    head, futures = time.monotonic(), []
    with pytest.raises(KeyboardInterrupt), concurrency.pool(1) as pool:
        futures = [pool.submit(slow, n) for n in range(5)]
        raise KeyboardInterrupt
    assert time.monotonic() - head < 0.5 and all(g.cancelled() for g in futures[1:])

"""Concurrent execution of independent jobs."""

import contextlib
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait

from builtalready.infra import progress


@contextlib.contextmanager
def pool(workers: int) -> Iterator[ThreadPoolExecutor]:
    """A thread pool that does not wait on exit and cancels the jobs still queued, so one Ctrl-C
    is enough. A job that is already running ends with its own timeout."""
    executor = ThreadPoolExecutor(max_workers=max(1, workers))
    try:
        yield executor
    finally:
        executor.shutdown(wait=False, cancel_futures=True)


def run_concurrently[T](jobs: Sequence[Callable[[], T]], stage: str = "") -> list[Future[T]]:
    """Run independent jobs at the same time and wait for all of them. Returns the finished
    futures in the order of `jobs`; an error is raised again by `result()`, so the caller can
    catch it as in a sequential run. With the `stage` of `progress` that they belong to, a
    pulse says how many are done."""
    with pool(len(jobs)) as executor, progress.counted(stage, len(jobs)) as finished:
        futures = [executor.submit(job) for job in jobs]
        for future in futures:
            future.add_done_callback(finished)
        wait(futures)
    return futures

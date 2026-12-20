import asyncio
import random
from typing import Awaitable, Callable, TypeVar

T = TypeVar("T")


class RateLimitedGate:
    def __init__(self, max_concurrent: int = 3, min_interval_sec: float = 0.5) -> None:
        self._sem = asyncio.Semaphore(max_concurrent)
        self._min_interval = min_interval_sec
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def run_with_retry(
        self,
        fn: Callable[[], Awaitable[T]],
        *,
        retries: int = 3,
        base_delay: float = 1.0,
    ) -> T:
        async with self._sem:
            attempt = 0
            while True:
                async with self._lock:
                    loop = asyncio.get_running_loop()
                    now = loop.time()
                    wait = self._min_interval - (now - self._last_call)
                    if wait > 0:
                        await asyncio.sleep(wait)
                    self._last_call = loop.time()

                try:
                    return await fn()
                except Exception as exc:
                    msg = str(exc).lower()
                    is_transient = any(
                        token in msg
                        for token in ("429", "rate limit", "resource_exhausted", "503", "502", "timeout", "temporarily")
                    )
                    if not is_transient or attempt >= retries:
                        raise
                    delay = base_delay * (2 ** attempt) + random.uniform(0.1, 0.6)
                    attempt += 1
                    await asyncio.sleep(delay)
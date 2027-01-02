"""Students first: background LLM work never runs while a student reply does.

On this hardware Ollama answers one request at a time, so a background call
would leave the student waiting. When a student reply starts, the background
call in progress is cancelled (which makes Ollama stop) and repeated later.

In-process only, like generation_registry: correct for a single uvicorn worker.
"""
import asyncio
import contextlib
import time
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any, TypeVar

T = TypeVar("T")

# Pause after a student reply before background work resumes. Ollama keeps one
# prompt in its cache: a background call replaces the conversation's, and the
# student's next reply then starts in about 65 s instead of 10-14 s (measured
# with gemma4:e2b on CPU). So the pause covers the time to read and write.
QUIET_SECONDS = 120.0


class LLMPriority:
    def __init__(self, quiet_seconds: float = QUIET_SECONDS) -> None:
        self.quiet_seconds = quiet_seconds
        self._replies = 0
        self._last_reply = float("-inf")
        self._idle = asyncio.Event()
        self._idle.set()
        self._background: asyncio.Task | None = None

    @contextlib.asynccontextmanager
    async def student_reply(self) -> AsyncIterator[None]:
        """Hold while generating a reply for a student."""
        self._replies += 1
        self._idle.clear()
        try:
            task = self._background
            if task is not None and not task.done():
                task.cancel()
                await asyncio.wait({task})
            yield
        finally:
            self._replies -= 1
            self._last_reply = time.monotonic()
            if self._replies == 0:
                self._idle.set()

    async def run_background(self, call: Callable[[], Coroutine[Any, Any, T]]) -> T:
        """Result of `call()`, run with no student reply in progress. A call
        cancelled by a student reply is started again afterwards."""
        while True:
            await self._wait_until_quiet()
            # No await between the check above and this line.
            task = self._background = asyncio.create_task(call())
            try:
                await asyncio.wait({task})
            except asyncio.CancelledError:
                task.cancel()
                await asyncio.wait({task})
                raise
            finally:
                self._background = None
            if not task.cancelled():
                return task.result()

    async def _wait_until_quiet(self) -> None:
        while True:
            if self._replies:
                await self._idle.wait()
                continue
            pause = self._last_reply + self.quiet_seconds - time.monotonic()
            if pause <= 0:
                return
            await asyncio.sleep(pause)


llm_priority = LLMPriority()

"""Call the MCP tool servers safely.

Three rules, from spec 7.4, and the reliability tests exist for each:

1. Every call has a hard timeout. A tool that hangs cannot hang the incident.
2. Up to three attempts with exponential backoff and jitter, then give up and
   return a failed result. The agent carries on with what it has.
3. Every attempt is written to `tool_calls`, successes included.

The servers run as stdio subprocesses and are started once per client, not once
per call -- spawning a Python interpreter for each of six tool calls would cost
more than the calls themselves.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential_jitter,
)

from incidentscribe.config import PROJECT_ROOT, settings
from incidentscribe.db.models import ToolCallStatus
from incidentscribe.tools.base import (
    NullRecorder,
    ToolCallFailed,
    ToolCallRecorder,
    ToolResult,
)
from incidentscribe.tools.truncate import cap_list, truncate_value

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ServerSpec:
    name: str
    module: str
    tools: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)


LOGS_SERVER = ServerSpec(
    name="logs",
    module="incidentscribe.mcp_servers.logs_server",
    tools=("search_logs", "error_summary"),
)
GIT_SERVER = ServerSpec(
    name="git",
    module="incidentscribe.mcp_servers.git_server",
    tools=("recent_commits", "show_diff"),
)
DEFAULT_SERVERS = (LOGS_SERVER, GIT_SERVER)

# The bulk of a response lives in a list. Cap it before the character limit
# does, so the model sees whole records rather than a half-cut last one.
# Every list field is capped, not only the ones named here: a cap you have to
# remember to add is a cap a new tool will not have.
DEFAULT_LIST_CAP = 60
LIST_CAPS = {
    "search_logs": {"lines": 60},
    "error_summary": {"errors": 20},
    "recent_commits": {"commits": 20},
}


class ToolClient:
    """Open the tool servers, call them, and account for every attempt."""

    def __init__(
        self,
        servers: tuple[ServerSpec, ...] = DEFAULT_SERVERS,
        *,
        recorder: ToolCallRecorder | None = None,
        timeout: float | None = None,
        max_attempts: int = 3,
    ) -> None:
        self._servers = servers
        self._recorder = recorder or NullRecorder()
        self._timeout = timeout if timeout is not None else settings.tool_timeout_seconds
        self._max_attempts = max_attempts
        self._sessions: dict[str, ClientSession] = {}
        self._tool_to_server = {tool: spec.name for spec in servers for tool in spec.tools}
        self._stack: AsyncExitStack | None = None

    async def __aenter__(self) -> ToolClient:
        self._stack = AsyncExitStack()
        await self._stack.__aenter__()
        for spec in self._servers:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", spec.module],
                cwd=str(PROJECT_ROOT),
                env={**os.environ, **spec.env},
            )
            read, write = await self._stack.enter_async_context(stdio_client(params))
            session = await self._stack.enter_async_context(ClientSession(read, write))
            await session.initialize()
            self._sessions[spec.name] = session
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._sessions.clear()
        if self._stack is not None:
            await self._stack.__aexit__(exc_type, exc, tb)
            self._stack = None

    async def call(
        self, tool: str, args: dict[str, Any], *, incident_id: int | None = None
    ) -> ToolResult:
        """Call one tool. Returns a result; never raises for a tool failure."""
        if tool not in self._tool_to_server:
            raise KeyError(f"unknown tool {tool!r}; known: {sorted(self._tool_to_server)}")

        attempts_made = 0
        last: ToolCallFailed | None = None

        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self._max_attempts),
                wait=wait_exponential_jitter(multiplier=0.2, max=2.0),
                retry=retry_if_exception_type(ToolCallFailed),
                reraise=True,
            ):
                with attempt:
                    attempts_made = attempt.retry_state.attempt_number
                    return await self._call_once(tool, args, incident_id, attempts_made)
        except ToolCallFailed as failure:
            last = failure

        message = str(last) if last else "unknown failure"
        status = last.status if last else ToolCallStatus.error
        log.warning("tool %s gave up after %d attempts: %s", tool, attempts_made, message)
        return ToolResult(
            tool=tool,
            ok=False,
            error=message,
            status=status,
            attempts=attempts_made,
        )

    async def _call_once(
        self, tool: str, args: dict[str, Any], incident_id: int | None, attempt: int
    ) -> ToolResult:
        session = self._sessions.get(self._tool_to_server[tool])
        if session is None:
            raise ToolCallFailed(f"server for {tool!r} is not running")

        started = time.perf_counter()
        status = ToolCallStatus.error
        error: str | None = None
        try:
            async with asyncio.timeout(self._timeout):
                raw = await session.call_tool(tool, args)
        except TimeoutError as exc:
            error = f"timed out after {self._timeout:g}s"
            status = ToolCallStatus.timeout
            raise ToolCallFailed(error, ToolCallStatus.timeout) from exc
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            raise ToolCallFailed(error) from exc
        else:
            if _is_error(raw):
                error = _error_text(raw)
                raise ToolCallFailed(error)
            data, truncated = self._payload(tool, raw)
            status = ToolCallStatus.ok
            return ToolResult(
                tool=tool,
                ok=True,
                data=data,
                status=status,
                duration_ms=_elapsed_ms(started),
                attempts=attempt,
                truncated=truncated,
            )
        finally:
            await self._recorder.record(
                incident_id=incident_id,
                tool=tool,
                args=args,
                duration_ms=_elapsed_ms(started),
                status=status,
                attempt=attempt,
                error=error,
            )

    def _payload(self, tool: str, raw: Any) -> tuple[dict[str, Any], bool]:
        """Read the tool's dict out of the MCP result, then cap it.

        Structured content first: the day a server annotates its return type the
        SDK fills it in, and parsing text is the fallback, not the plan.
        """
        payload = getattr(raw, "structuredContent", None) or getattr(
            raw, "structured_content", None
        )
        if payload is None:
            payload = json.loads(_text_of(raw))
        if not isinstance(payload, dict):
            payload = {"value": payload}

        caps = LIST_CAPS.get(tool, {})
        capped = False
        for key, value in list(payload.items()):
            if isinstance(value, list):
                payload, cut = cap_list(payload, key, caps.get(key, DEFAULT_LIST_CAP))
                capped = capped or cut

        payload, cut = truncate_value(payload, settings.tool_output_char_limit)
        return payload, capped or cut


def _elapsed_ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _is_error(raw: Any) -> bool:
    """The SDK has spelled this `isError` and `is_error` in different versions."""
    for name in ("is_error", "isError"):
        value = getattr(raw, name, None)
        if value is not None:
            return bool(value)
    return False


def _text_of(raw: Any) -> str:
    blocks = getattr(raw, "content", None) or []
    for block in blocks:
        text = getattr(block, "text", None)
        if text:
            return text
    raise ToolCallFailed("tool returned no text content")


def _error_text(raw: Any) -> str:
    try:
        return _text_of(raw)[:500]
    except ToolCallFailed:
        return "tool reported an error with no detail"

"""HTTP pusher — idempotent contract: 201 new, 200 already known (section 8.4).

4xx = structural, never retried. 5xx/timeout = retry, same session_id.
"""

from __future__ import annotations

import logging
from typing import Any

import aiohttp

from .const import DEFAULT_TIMEOUT

_LOGGER = logging.getLogger(__name__)


class PushResult:
    def __init__(self, delivered: bool, retryable: bool, status: int | None = None, detail: str = "") -> None:
        self.delivered = delivered
        self.retryable = retryable
        self.status = status
        self.detail = detail


async def push_session(
    url: str,
    payload: dict[str, Any],
    auth_header: str | None = None,
    auth_token: str | None = None,
    timeout: int = DEFAULT_TIMEOUT,
) -> PushResult:
    headers = {"Content-Type": "application/json"}
    if auth_header and auth_token:
        headers[auth_header] = auth_token
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(url, json=payload, headers=headers, timeout=timeout) as resp:
                if resp.status in (200, 201):
                    return PushResult(delivered=True, retryable=False, status=resp.status)
                if 400 <= resp.status < 500:
                    _LOGGER.warning(
                        "push rejected (structural, no retry): %s %s", resp.status, await resp.text()
                    )
                    return PushResult(delivered=False, retryable=False, status=resp.status)
                _LOGGER.warning("push failed (retryable): %s", resp.status)
                return PushResult(delivered=False, retryable=True, status=resp.status)
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.warning("push failed (retryable): %s", err)
        return PushResult(delivered=False, retryable=True, detail=str(err))

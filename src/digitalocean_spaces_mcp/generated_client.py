"""HTTP adapter for the spec-generated DigitalOcean API v2 tools (tools/generated.py).

Returns only the response body. One request-scoped instance per tool call, built from the caller's own
token; nothing is cached across tenants. Retry policy: GET retries 429, 5xx and network errors; a change
(POST/PUT/PATCH/DELETE) is sent exactly once and redirects are never followed. A change whose outcome is not clear
(3xx, 200 with an empty or non-JSON body) raises with refused=False. Failures raise GeneratedApiError (carries the
HTTP status for the shared error envelope).
"""
import asyncio
import json
import re

import httpx

MAX_RETRIES = 4
MAX_WAIT_SECONDS = 30.0
DEFAULT_BASE_URL = "https://api.digitalocean.com"
# Operations the public spec serves from other hosts (same bearer token), by path prefix.
_OTHER_HOSTS = []


class GeneratedApiError(Exception):
    """Upstream HTTP failure for spec-generated tools; carries the status code for the error envelope."""

    def __init__(self, status_code: int, message: str, refused: bool | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.refused = refused  # False: outcome of a change is not known


def _backoff(attempt: int) -> float:
    return min(2.0 ** (attempt - 1), MAX_WAIT_SECONDS)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, min(float(value), MAX_WAIT_SECONDS))
    except ValueError:
        return None


def _message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        for key in ("message", "error", "detail"):
            if isinstance(body.get(key), str) and body[key]:
                return body[key]
    return f"DigitalOcean API returned HTTP {response.status_code}"


def _base_for(path: str, default: str) -> str:
    for pattern, host in _OTHER_HOSTS:
        if re.match(pattern, path):
            return host
    return default


class GeneratedClient:
    def __init__(self, token: str, base_url: str = DEFAULT_BASE_URL, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._token = token
        self._base_url = base_url.rstrip("/")
        self._transport = transport

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body: dict | list | None = None,
        form_body: dict | None = None,
        multipart_body: dict | None = None,
        content: str | bytes | None = None,
        content_type: str | None = None,
        headers: dict | None = None,
        **_unused,
    ):
        if not path.startswith("/"):
            raise GeneratedApiError(400, "Invalid path")
        call_headers = {"Accept": "application/json", **(headers or {}), "Authorization": f"Bearer {self._token}"}
        if content is not None and content_type:
            call_headers["Content-Type"] = content_type
        files = {str(k): (None, v if isinstance(v, str) else json.dumps(v)) for k, v in multipart_body.items()} if multipart_body else None
        timeout = httpx.Timeout(connect=5.0, read=60.0, write=30.0, pool=30.0)
        base = _base_for(path, self._base_url)
        is_change = method != "GET"
        async with httpx.AsyncClient(base_url=base, timeout=timeout, transport=self._transport, follow_redirects=False) as client:
            attempt = 0
            while True:
                attempt += 1
                try:
                    response = await client.request(
                        method, path, params={k: v for k, v in (params or {}).items() if v is not None} or None,
                        json=json_body, data=form_body or None, files=files, content=content, headers=call_headers,
                    )
                except (httpx.ConnectError, httpx.ReadTimeout, httpx.ConnectTimeout):
                    if not is_change and attempt <= MAX_RETRIES:
                        await asyncio.sleep(_backoff(attempt))
                        continue
                    raise
                status = response.status_code
                if is_change and status < 400:
                    if status == 204:
                        return None
                    if 300 <= status < 400:
                        raise GeneratedApiError(status, f"DigitalOcean API answered HTTP {status} (redirect, not followed)", refused=False)
                    try:
                        data = response.json() if response.content else None
                    except ValueError:
                        data = None
                    if data is None:
                        raise GeneratedApiError(status, "DigitalOcean API answered without a JSON body", refused=False)
                    return data
                if status < 400:
                    if 300 <= status < 400:
                        raise GeneratedApiError(status, f"DigitalOcean API answered HTTP {status} (redirect, not followed)")
                    if status == 204 or not response.content:
                        return None
                    try:
                        return response.json()
                    except ValueError:
                        return response.text[:20000]
                retry = not is_change and (status == 429 or status >= 500)
                if retry and attempt <= MAX_RETRIES:
                    delay = _retry_after(response)
                    await asyncio.sleep(delay if delay is not None else _backoff(attempt))
                    continue
                raise GeneratedApiError(status, _message(response))

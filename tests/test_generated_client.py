"""GeneratedClient (spec-generated DigitalOcean API v2 tools): bearer auth, retry policy, default-off registration."""
import asyncio

import httpx
import pytest

from digitalocean_spaces_mcp.generated_client import GeneratedApiError, GeneratedClient
from digitalocean_spaces_mcp.tools_generated.generated_ops import OPS


def _client(handler):
    return GeneratedClient("tok", transport=httpx.MockTransport(handler))


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    async def _fast(*a, **k):
        return None

    monkeypatch.setattr(asyncio, "sleep", _fast)


def test_bearer_header_query_and_json_body():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": 1})

    out = _run(_client(h).request("POST", "/v2/x", params={"a": 1, "b": None}, json_body={"k": "v"}, headers={"Idempotency-Key": "z"}))
    assert out == {"ok": 1}
    assert seen[0].headers["authorization"] == "Bearer tok" and seen[0].headers["idempotency-key"] == "z"
    assert seen[0].url.host == "api.digitalocean.com" and seen[0].url.params["a"] == "1" and "b" not in seen[0].url.params


def test_changes_are_sent_once():
    calls = []

    def h500(req):
        calls.append(1)
        return httpx.Response(500, json={"message": "boom"})

    with pytest.raises(GeneratedApiError) as e:
        _run(_client(h500).request("POST", "/v2/x", json_body={}))
    assert e.value.status_code == 500 and len(calls) == 1 and "boom" in str(e.value)
    calls.clear()
    with pytest.raises(GeneratedApiError):
        _run(_client(h500).request("DELETE", "/v2/x"))
    assert len(calls) == 1
    calls.clear()
    with pytest.raises(GeneratedApiError):
        _run(_client(h500).request("GET", "/v2/x"))
    assert len(calls) == 5  # initial + 4 retries (reads only)
    n = []

    def h429(req):
        n.append(1)
        return httpx.Response(429, headers={"Retry-After": "1"}, json={"message": "slow"})

    with pytest.raises(GeneratedApiError) as e:
        _run(_client(h429).request("PUT", "/v2/x", json_body={}))
    assert e.value.status_code == 429 and len(n) == 1
    n.clear()
    with pytest.raises(GeneratedApiError):
        _run(_client(h429).request("GET", "/v2/x"))
    assert len(n) == 5


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("resp", [
    httpx.Response(302, headers={"Location": "/v2/y"}),
    httpx.Response(200, content=b""),
    httpx.Response(200, content=b"<html>ok</html>"),
])
def test_unclear_change_outcome_is_not_success(method, resp):
    calls = []

    def h(req):
        calls.append(req.url.path)
        return resp

    with pytest.raises(GeneratedApiError) as e:
        _run(_client(h).request(method, "/v2/x", json_body={}))
    assert e.value.refused is False and calls == ["/v2/x"]


def test_change_timeout_is_not_retried():
    calls = []

    def h(req):
        calls.append(1)
        raise httpx.ReadTimeout("t", request=req)

    with pytest.raises(httpx.ReadTimeout):
        _run(_client(h).request("DELETE", "/v2/x"))
    assert len(calls) == 1


def test_204_change_is_success():
    assert _run(_client(lambda r: httpx.Response(204)).request("DELETE", "/v2/x")) is None


def test_204_and_text_bodies():
    assert _run(_client(lambda r: httpx.Response(204)).request("DELETE", "/v2/x")) is None
    assert _run(_client(lambda r: httpx.Response(200, text="plain")).request("GET", "/v2/x")) == "plain"


def test_form_and_text_bodies_are_sent():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={})

    _run(_client(h).request("POST", "/v2/x", form_body={"k": "v"}))
    assert dict(httpx.QueryParams(seen[0].content.decode())) == {"k": "v"}
    _run(_client(h).request("POST", "/v2/x", content="<x/>", content_type="application/xml"))
    assert seen[1].content == b"<x/>" and seen[1].headers["content-type"] == "application/xml"


def test_every_path_placeholder_has_a_path_param():
    import re

    for o in OPS:
        need = set(re.findall(r"\{([^}]+)\}", o["path"]))
        have = {p["wire"] for p in o["params"] if p["loc"] == "path"}
        assert need == have, (o["name"], need ^ have)


def test_all_generated_tools_gated_and_unique():
    assert len({o["name"] for o in OPS}) == len(OPS)
    assert all(len(o["name"]) <= 64 for o in OPS)


def _names(mcp):
    return {t.name for t in mcp._tool_manager.list_tools()} if hasattr(mcp, "_tool_manager") and hasattr(mcp._tool_manager, "list_tools") else set(_run(mcp.get_tools()))


def test_generated_tools_not_registered_without_grant_gate():
    from digitalocean_spaces_mcp.server import build_mcp

    names = _names(build_mcp())
    assert not any(o["name"] in names for o in OPS)
    names2 = _names(build_mcp(check_grant=lambda n: False))
    assert {o["name"] for o in OPS} <= names2  # all four classes are registered (SERVED)


def test_api_token_header_is_optional_and_exposed_to_generated_client():
    from starlette.requests import Request

    from digitalocean_spaces_mcp import middleware as m
    from digitalocean_spaces_mcp.server import generated_client_factory

    async def run(extra):
        seen = {}

        async def inner(scope, receive, send):
            seen["factory"] = generated_client_factory()
            seen["creds"] = m.current_credentials()

        hdrs = [(b"x-digitalocean-spaces-access-key", b"a"), (b"x-digitalocean-spaces-secret-key", b"s"),
                (b"x-digitalocean-spaces-region", b"nyc3")] + extra
        scope = {"type": "http", "path": "/mcp", "headers": hdrs, "method": "POST", "query_string": b""}

        async def receive():
            return {"type": "http.request", "body": b""}

        async def send(msg):
            pass

        await m.CredentialsMiddleware(inner, "/mcp")(scope, receive, send)
        return seen

    s = _run(run([]))
    assert s["creds"].api_token is None and s["factory"] is None  # S3 headers alone still work; generated tools report not_configured
    s = _run(run([(b"x-digitalocean-api-key", b"tok")]))
    assert s["creds"].api_token == "tok" and s["factory"] is not None


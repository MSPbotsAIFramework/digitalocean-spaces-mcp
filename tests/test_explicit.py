# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Generated tools ship switched off: listed and run only for requests that carry the explicit header.

Everything is offline: httpx.AsyncClient.send is replaced, nothing reaches the vendor.
"""
import asyncio
import json

import httpx
import pytest
from starlette.testclient import TestClient

from digitalocean_spaces_mcp import __main__ as entry
from digitalocean_spaces_mcp.server import build_app, build_mcp
from digitalocean_spaces_mcp.tools_generated import explicit
from digitalocean_spaces_mcp.tools_generated.generated_ops import OPS
from .test_generated import _args

OPEN = {explicit.HEADER: "1"}
CREDS = {"X-DigitalOcean-Spaces-Access-Key": "a", "X-DigitalOcean-Spaces-Secret-Key": "s", "X-DigitalOcean-Spaces-Region": "nyc3", "X-DigitalOcean-Api-Key": "tok"}
BODY = {"jsonrpc": "2.0", "id": "1", "visa": "v", "result": {"result": []}, "data": [], "meta": {}, "items": []}


def _result(response):
    if response.headers["content-type"].startswith("text/event-stream"):  # the transport answers as one SSE message
        data = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        return json.loads(data[-1])["result"]
    return response.json()["result"]


@pytest.fixture
def rpc(monkeypatch):
    sent = []

    async def send(client, request, **kw):
        sent.append(request)
        return httpx.Response(200, json=BODY, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    app = build_app(check_grant=explicit.opened)
    with TestClient(app) as client:

        def call(method, params=None, headers=None):
            r = client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                headers={"Accept": "application/json, text/event-stream", **CREDS, **(headers or {})},
            )
            assert r.status_code == 200, r.text
            return _result(r)

        call.sent = sent
        yield call


def tools(result):
    return {t["name"]: t for t in result["tools"]}


def _served(cls):
    return [op["name"] for op in OPS if op["cls"] == cls]


def test_listed_only_with_the_header(rpc):
    plain = tools(rpc("tools/list"))
    opened = tools(rpc("tools/list", headers=OPEN))
    original = {t.name for t in asyncio.run(build_mcp().list_tools())}
    assert set(plain) == original  # without the header: exactly the tools there were before
    new = set(opened) - set(plain)
    assert new == {o["name"] for o in OPS} and new
    assert all(opened[n]["_meta"][explicit.MARK] is True for n in new)
    assert {n: opened[n] for n in plain} == plain
    assert set(tools(rpc("tools/list"))) == set(plain)


def test_a_new_tool_is_refused_without_the_header(rpc):
    op = next(o for o in OPS if o["cls"] == "read")
    refused = rpc("tools/call", {"name": op["name"], "arguments": _args(op)})
    assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
    assert not rpc.sent  # nothing went to the vendor


def test_a_new_tool_runs_with_the_header(rpc):
    op = next(o for o in OPS if o["cls"] == "read")
    result = rpc("tools/call", {"name": op["name"], "arguments": _args(op)}, OPEN)
    assert not result.get("isError"), result
    assert rpc.sent


@pytest.mark.parametrize("cls", ["read", "restricted_read", "write", "high_risk"])
def test_the_header_opens_every_class(rpc, cls):
    names = _served(cls)
    assert names
    assert not set(names) & set(tools(rpc("tools/list")))
    assert set(names) <= set(tools(rpc("tools/list", headers=OPEN)))
    for name in names:
        refused = rpc("tools/call", {"name": name, "arguments": _args(next(o for o in OPS if o["name"] == name))})
        assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
    assert not rpc.sent


def test_production_entry_passes_the_gate(monkeypatch):
    seen = {}

    def fake(*a, **k):
        seen.update(k)
        return object()

    monkeypatch.setattr(entry, 'build_app', fake)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    entry.main()
    assert seen["check_grant"] is explicit.opened

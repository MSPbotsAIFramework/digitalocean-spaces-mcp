"""Spaces key secrets: only the create tool returns the secret, in full; every other tool withholds it."""
import asyncio
import json

import httpx
import pytest
from mcp.server.fastmcp import FastMCP

from digitalocean_spaces_mcp.generated_client import GeneratedClient
from digitalocean_spaces_mcp.tools_generated import generated as G

LONG = "S" * 900
KEY = {"access_key": "DO00ABC", "name": "ci", "secret_key": LONG, "grants": [{"bucket": "b", "permission": "read"}], "created_at": "2026-01-01"}


def _app(handler):
    app = FastMCP("t")
    G.register(app, lambda: GeneratedClient("tok", transport=httpx.MockTransport(handler)), check_grant=lambda n: True)
    return app


def _call(app, name, args):
    res = asyncio.run(app.call_tool(name, args))
    content = res[0] if isinstance(res, tuple) else res
    return "".join(c.text for c in content)


def _tool(app, name):
    return asyncio.run(app.get_tool(name)) if hasattr(app, "get_tool") and asyncio.iscoroutinefunction(app.get_tool) else app._tool_manager.get_tool(name)


def test_create_returns_full_secret_and_says_so():
    app = _app(lambda r: httpx.Response(201, json={"key": KEY}))
    out = _call(app, "spaces_spaces_key_create", {"body": {"name": "ci", "grants": []}})
    assert LONG in out and "DO00ABC" in out
    assert _tool(app, "spaces_spaces_key_create").description.startswith("Returns a password / secret in plain text")


@pytest.mark.parametrize("name,args", [
    ("spaces_spaces_key_get", {"access_key": "DO00ABC"}),
    ("spaces_spaces_key_list", {}),
    ("spaces_spaces_key_update", {"access_key": "DO00ABC", "body": {"name": "n"}}),
    ("spaces_spaces_key_patch", {"access_key": "DO00ABC", "body": {"name": "n"}}),
])
def test_other_tools_withhold_secret_but_keep_the_id(name, args):
    payload = {"key": KEY, "keys": [KEY]}
    app = _app(lambda r: httpx.Response(200, json=payload))
    out = _call(app, name, args)
    assert "S" * 20 not in out.replace("DO00ABC", "")
    assert "secret_key" not in out and "DO00ABC" in out, out

"""Entry point: run the Streamable HTTP server with uvicorn."""

from __future__ import annotations

import uvicorn

from .server import build_app
from .tools_generated import explicit
from .settings import settings


def main() -> None:
    uvicorn.run(build_app(check_grant=explicit.opened), host=settings.mcp_http_host, port=settings.mcp_http_port)


if __name__ == "__main__":
    main()

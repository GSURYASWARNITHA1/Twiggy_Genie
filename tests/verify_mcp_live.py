"""Live Streamable HTTP MCP server + real MCP SDK client verification."""
from __future__ import annotations

import asyncio
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from backend.auth import create_access_token, hash_password
from backend.database import SessionLocal, init_db
from backend.models import User


async def _verify(url: str, token: str) -> None:
    # 1. Authenticated client: discover tools, execute public & auth tools
    async with httpx.AsyncClient(trust_env=False, headers={"Authorization": f"Bearer {token}"}) as http_client:
        async with streamable_http_client(url, http_client=http_client) as (r, w):
            async with ClientSession(r, w) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = [t.name for t in tools.tools]
                print(f"MCP_TOOLS_COUNT: {len(names)}")
                print(f"MCP_TOOL_NAMES: {names}")

                res_pub = await session.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 2})
                print(f"MCP_SEARCH_RESTAURANTS_OK: {not res_pub.is_error}")

                res_cart = await session.call_tool("get_cart", {})
                print(f"MCP_AUTHENTICATED_GET_CART_OK: {not res_cart.is_error}")

    # 2. Unauthenticated client: auth-protected tool must fail
    async with httpx.AsyncClient(trust_env=False) as http_client2:
        async with streamable_http_client(url, http_client=http_client2) as (r2, w2):
            async with ClientSession(r2, w2) as session2:
                await session2.initialize()
                res_unauth = await session2.call_tool("get_cart", {})
                print(f"MCP_UNAUTHENTICATED_GET_CART_BLOCKED: {res_unauth.is_error}")


def main() -> None:
    init_db()
    db = SessionLocal()
    uid = f"mcp-{uuid.uuid4().hex[:8]}"
    user = User(
        id=uid,
        email=f"{uid}@mcp.local",
        name="MCP Tester",
        password_hash=hash_password("Pass123!"),
    )
    db.add(user)
    db.commit()
    token = create_access_token(uid, user.email)
    db.close()

    proc = subprocess.Popen(
        [sys.executable, "-m", "mcp_server.server"],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        time.sleep(2.5)
        asyncio.run(_verify("http://127.0.0.1:8001/mcp", token))
    finally:
        proc.terminate()
        try:
            out, err = proc.communicate(timeout=3)
        except Exception:
            proc.kill()
            out, err = proc.communicate()
        if err:
            print("=== MCP SERVER STDERR ===")
            print(err.decode("utf-8", errors="replace"))
        # Cleanup test user
        db = SessionLocal()
        u = db.query(User).filter(User.id == uid).first()
        if u:
            db.delete(u)
            db.commit()
        db.close()


if __name__ == "__main__":
    main()

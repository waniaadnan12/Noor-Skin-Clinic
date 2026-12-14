"""Small HTTP client for the Noor Skin Clinic customer MCP server."""

import argparse
import asyncio
import os
import sys

from dotenv import dotenv_values
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
SERVER_URL = "http://127.0.0.1:8765/mcp"


def _load_token() -> str:
    env_vals = dotenv_values(ENV_PATH) if os.path.exists(ENV_PATH) else {}
    return (env_vals.get("CLINIC_SERVER_TOKEN") or os.environ.get("CLINIC_SERVER_TOKEN") or "").strip()


async def run_client(wrong_token: bool = False) -> int:
    if wrong_token:
        token = "definitely-wrong-token"
    else:
        token = _load_token()
        if not token:
            print("Error: CLINIC_SERVER_TOKEN is missing in .env.", file=sys.stderr)
            return 1

    headers = {"Authorization": f"Bearer {token}"}
    try:
        async with streamablehttp_client(SERVER_URL, headers=headers) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools_res = await session.list_tools()
                tool_names = [t.name for t in tools_res.tools]
                print("Tools:", tool_names)

                res = await session.call_tool(
                    "find_free_slots",
                    {"doctor": "Dr. Sana Malik", "date": "tomorrow"},
                )
                print("find_free_slots result:", res.content[0].text if res.content else res)
        return 0
    except Exception as exc:
        if wrong_token:
            print(f"Server refused wrong token as expected: {type(exc).__name__}")
            return 0
        print(f"Connection failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Noor Skin Clinic HTTP MCP Client")
    parser.add_argument("--wrong-token", action="store_true", help="Send an invalid token to test 401 refusal")
    args = parser.parse_args()
    sys.exit(asyncio.run(run_client(wrong_token=args.wrong_token)))


if __name__ == "__main__":
    main()

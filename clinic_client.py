"""Small HTTP client for the Noor Skin Clinic MCP server (customer door)."""
import asyncio
import os
import sys

from dotenv import load_dotenv
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

load_dotenv()

URL = "http://127.0.0.1:8765/mcp"


async def run(token: str) -> None:
    # The token goes in the Authorization header of every request.
    http_client = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    async with http_client:
        async with streamable_http_client(URL, http_client=http_client) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                print("Tools offered on the customer door:")
                for tool in tools.tools:
                    print(" -", tool.name)
                result = await session.call_tool(
                    "find_free_slots",
                    {"doctor": "Dr. Sana Malik", "date": "tomorrow"},
                )
                print("\nfind_free_slots result:")
                for item in result.content:
                    print(getattr(item, "text", item))


def main() -> None:
    wrong = "--wrong-token" in sys.argv
    token = "this-is-a-wrong-token" if wrong else os.getenv("CLINIC_SERVER_TOKEN", "")
    if not token:
        print("CLINIC_SERVER_TOKEN is missing in .env", file=sys.stderr)
        sys.exit(1)
    try:
        asyncio.run(run(token))
    except BaseException as exc:  # a refused connection shows up as an error
        if wrong:
            print("Refused, as expected: the server did not accept the wrong token.")
            return
        print(f"Could not reach the clinic server: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
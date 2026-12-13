"""Terminal chat agent for Noor Skin Clinic powered by our MCP server (clinic_server.py)."""

import asyncio
import json
import os
import sys

from dotenv import load_dotenv
from google import genai
from google.genai import types
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from agent import (
    MODEL_NAME,
    call_gemini_with_retry,
    clean_reply,
    get_clinic_now,
    get_system_instruction,
)

load_dotenv()

EXTRA_CONFIRM_INSTRUCTION = (
    "\n\nCONFIRMATION RULE:\n"
    "- The app asks the patient for confirmation itself before any booking, cancellation, "
    "or rescheduling tool runs. Do NOT ask the patient to confirm again in the chat."
)


def mcp_tools_to_gemini_declarations(mcp_tools) -> list[types.FunctionDeclaration]:
    """Convert MCP tool definitions into Gemini FunctionDeclaration objects."""
    declarations = []
    for t in mcp_tools:
        declarations.append(
            types.FunctionDeclaration(
                name=t.name,
                description=t.description or "",
                parameters_json_schema=t.input_schema,
            )
        )
    return declarations


def extract_mcp_result(result) -> dict:
    """Extract a plain dict/text payload from an MCP CallToolResult."""
    if getattr(result, "structured_content", None) is not None:
        data = result.structured_content
    else:
        texts = [c.text for c in (result.content or []) if hasattr(c, "text") and c.text]
        joined = "\n".join(texts).strip()
        try:
            data = json.loads(joined)
        except Exception:
            data = {"message": joined} if joined else {}

    if getattr(result, "is_error", False):
        if isinstance(data, dict) and "error" not in data:
            return {"error": data.get("message") or str(data)}
        if not isinstance(data, dict):
            return {"error": str(data)}
    return data if isinstance(data, dict) else {"result": data}


async def run_chat() -> None:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY is missing. Please set it in .env or your environment.", file=sys.stderr)
        sys.exit(1)

    server_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clinic_server.py")
    server_params = StdioServerParameters(command=sys.executable, args=[server_path])

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            tools_result = await session.list_tools()
            mcp_tools = tools_result.tools
            read_only_map = {
                t.name: bool(t.annotations and t.annotations.read_only_hint is True)
                for t in mcp_tools
            }
            gemini_decls = mcp_tools_to_gemini_declarations(mcp_tools)

            client = genai.Client(api_key=api_key)
            config = types.GenerateContentConfig(
                tools=[types.Tool(function_declarations=gemini_decls)],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                system_instruction=get_system_instruction(get_clinic_now()) + EXTRA_CONFIRM_INSTRUCTION,
                temperature=0.0,
            )

            print("=" * 60)
            print("Noor Skin Clinic MCP Chat Agent")
            print("Type 'bye' to exit.")
            print("=" * 60)

            history = []

            while True:
                try:
                    user_input = input("\nYou: ").strip()
                except (EOFError, KeyboardInterrupt):
                    print("\nAgent: Khuda Hafiz! Goodbye!")
                    break

                if not user_input:
                    continue
                if user_input.lower() == "bye":
                    print("\nAgent: Khuda Hafiz! Goodbye!")
                    break

                config.system_instruction = get_system_instruction(get_clinic_now()) + EXTRA_CONFIRM_INSTRUCTION
                history.append(types.Content(role="user", parts=[types.Part.from_text(text=user_input)]))

                final_text = ""
                for _turn in range(5):
                    response = call_gemini_with_retry(
                        client,
                        MODEL_NAME,
                        history,
                        config,
                        max_retries=3,
                    )

                    if response.function_calls:
                        fc_parts = [p for p in response.candidates[0].content.parts if p.function_call is not None]
                        history.append(types.Content(role="model", parts=fc_parts))

                        tool_response_parts = []
                        for fn_call in response.function_calls:
                            fn_name = fn_call.name
                            fn_args = fn_call.args or {}
                            print(f"\n[tool call] {fn_name}({json.dumps(fn_args)})")

                            is_read_only = read_only_map.get(fn_name, False)
                            if not is_read_only:
                                print(f"About to run {fn_name} with {json.dumps(fn_args)}")
                                try:
                                    ans = input("Patient, confirm? yes/no: ").strip().lower()
                                except (EOFError, KeyboardInterrupt):
                                    ans = "no"

                                if ans not in ("yes", "haan"):
                                    print(f"[blocked] {fn_name} was NOT sent to the server")
                                    res_payload = {"error": "The patient did not confirm this action."}
                                    print(f"[tool result] {json.dumps(res_payload)}")
                                    tool_response_parts.append(
                                        types.Part.from_function_response(name=fn_name, response={"result": res_payload})
                                    )
                                    continue

                            mcp_res = await session.call_tool(fn_name, fn_args)
                            res_payload = extract_mcp_result(mcp_res)
                            print(f"[tool result] {json.dumps(res_payload)}")
                            tool_response_parts.append(
                                types.Part.from_function_response(name=fn_name, response={"result": res_payload})
                            )

                        history.append(types.Content(role="user", parts=tool_response_parts))
                    else:
                        if response.candidates and response.candidates[0].content:
                            history.append(response.candidates[0].content)
                        final_text = response.text or ""
                        break

                if not final_text:
                    summary_resp = call_gemini_with_retry(
                        client,
                        MODEL_NAME,
                        history,
                        config,
                        max_retries=3,
                    )
                    if summary_resp.candidates and summary_resp.candidates[0].content:
                        history.append(summary_resp.candidates[0].content)
                    final_text = summary_resp.text or ""

                print(f"\nAgent: {clean_reply(final_text)}")


if __name__ == "__main__":
    asyncio.run(run_chat())

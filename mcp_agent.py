"""Noor Skin Clinic chat agent using tools from clinic_server.py over MCP stdio."""

import asyncio
import json
import os
import sys
from typing import Any, Optional

from dotenv import load_dotenv
from google import genai
from google.genai import types
from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

import guards
import memory
from agent import (
    MODEL_NAME,
    build_action_status_reply,
    call_gemini_with_retry,
    clean_reply,
    create_gemini_client,
    detect_patient_language,
    friendly_gemini_busy_reply,
    get_clinic_now,
    get_system_instruction,
    guard_unconfirmed_mutation_reply,
    is_gemini_transient_error,
    mask_args_for_log,
    maybe_fix_reply_language,
    patient_typed_name,
    resolve_session_phone,
    sanitize_ref_id,
    verify_lookup_credentials,
)

MAX_TURNS_PER_MESSAGE = 5


def is_read_only_tool(tool) -> bool:
    """Return True only if the MCP tool explicitly declares read_only_hint=True."""
    return bool(tool.annotations and tool.annotations.read_only_hint is True)


def has_docs_tool(mcp_tools) -> bool:
    """Return True if search_clinic_docs is present in the MCP tool list."""
    return any(getattr(t, "name", None) == "search_clinic_docs" for t in (mcp_tools or []))


def build_system_instruction(mcp_tools, now=None, patient_lang: Optional[str] = None) -> str:
    """Build system instruction, adding the RAG rule only when search_clinic_docs is available."""
    return (
        get_system_instruction(
            now or get_clinic_now(),
            include_docs_tool=has_docs_tool(mcp_tools),
            patient_lang=patient_lang,
        )
        + "\n\nIMPORTANT: Before calling book_slot, ALWAYS call find_free_slots(doctor=..., date=..., time=...) "
        "for that doctor, date, and time first, even when the patient gave all details, in English or Roman Urdu. "
        "The app asks the patient for confirmation itself, "
        "so do not ask again in the chat. "
        "If the patient declined, reply that nothing was done, and ask whether they want a different doctor or time. "
        "Never say the appointment is \"ready to be booked\" after a decline."
    )


def build_gemini_tools(mcp_tools) -> list[types.Tool]:
    """Convert MCP tool definitions into a Gemini Tool with FunctionDeclarations."""
    declarations = []
    for t in mcp_tools:
        declarations.append(
            types.FunctionDeclaration(
                name=t.name,
                description=t.description or "",
                parameters_json_schema=t.input_schema,
            )
        )
    return [types.Tool(function_declarations=declarations)]


def extract_tool_text(result) -> str:
    """Extract text content from an MCP CallToolResult."""
    if not result.content:
        return ""
    parts = []
    for item in result.content:
        text = getattr(item, "text", None)
        if text is not None:
            parts.append(text)
        else:
            parts.append(str(item))
    return "\n".join(parts)


def call_s3_turn(
    user_input: str,
    contents: list[types.Content],
    client,
    config: types.GenerateContentConfig,
    llm_fn=None,
) -> tuple[Optional[str], Any]:
    """Run S3 input guard, append redacted user message, and invoke LLM with prepared history."""
    _scr = guards.screen_input("S3", "mcp-cli", user_input)
    if _scr.get("reset_history"):
        contents.clear()
    if not _scr["allowed"]:
        return _scr["reply"], None

    contents.append(
        types.Content(role="user", parts=[types.Part.from_text(text=user_input)])
    )
    prepared_contents = memory.prepare_history(contents, session_key="S3:mcp-cli")
    fn = llm_fn or (lambda c, m, h, cfg: call_gemini_with_retry(c, m, h, cfg, max_retries=3))
    response = fn(client, MODEL_NAME, prepared_contents, config)
    candidate = response.candidates[0] if response.candidates else None
    if candidate and candidate.content:
        contents.append(candidate.content)
        return None, response
    return "(no response)", None


async def run_chat() -> None:
    memory.purge_expired()
    load_dotenv()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("Error: GEMINI_API_KEY is missing. Set it in .env or environment.", file=sys.stderr)
        sys.exit(1)

    client = create_gemini_client(api_key)
    server_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clinic_server.py")
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[server_path],
        env=dict(os.environ),
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            mcp_tools = tools_result.tools
            tool_map = {t.name: t for t in mcp_tools}
            gemini_tools = build_gemini_tools(mcp_tools)

            system_instruction = build_system_instruction(mcp_tools)
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=gemini_tools,
                temperature=0.0,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
            )

            contents: list[types.Content] = []
            print("Noor Skin Clinic MCP Agent ready. Type 'bye' to exit.", flush=True)

            while True:
                try:
                    user_input = input("You: ").strip()
                except EOFError:
                    break

                if not user_input:
                    continue
                if user_input.lower() == "bye":
                    print("Goodbye!", flush=True)
                    break

                init_len = len(contents)
                turn_lang = detect_patient_language([
                    *(str(getattr(p, "text", "") or "") for m in contents if getattr(m, "role", None) == "user" for p in (getattr(m, "parts", None) or []) if getattr(p, "text", None) is not None),
                    user_input,
                ])
                config.system_instruction = build_system_instruction(mcp_tools, patient_lang=turn_lang)
                try:
                    early_reply, response = call_s3_turn(user_input, contents, client, config)
                except Exception as exc:
                    if not is_gemini_transient_error(exc):
                        raise
                    del contents[init_len:]
                    print(f"Agent: {friendly_gemini_busy_reply()}", flush=True)
                    continue
                if early_reply is not None:
                    print(f"Agent: {early_reply}", flush=True)
                    continue

                mutating_succeeded = False
                last_mut_info = None
                lookup_ran = False
                session_phones = guards.get_session_phones("S3", "mcp-cli")
                patient_msgs = [
                    str(getattr(p, "text", "") or "")
                    for m in contents
                    if getattr(m, "role", None) == "user"
                    for p in (getattr(m, "parts", None) or [])
                    if getattr(p, "text", None) is not None
                ]
                lang = detect_patient_language(patient_msgs)
                try:
                    for _turn in range(MAX_TURNS_PER_MESSAGE):
                        if _turn > 0:
                            prepared_contents = memory.prepare_history(contents, session_key="S3:mcp-cli")
                            response = call_gemini_with_retry(
                                client,
                                MODEL_NAME,
                                prepared_contents,
                                config,
                                max_retries=3,
                            )
                            candidate = response.candidates[0] if response.candidates else None
                            if not candidate or not candidate.content:
                                print("Agent: (no response)", flush=True)
                                break
                            contents.append(candidate.content)
                        else:
                            candidate = response.candidates[0]

                        function_calls = [
                            part.function_call
                            for part in (candidate.content.parts or [])
                            if part.function_call is not None
                        ]

                        if not function_calls:
                            fixed_txt = maybe_fix_reply_language(
                                clean_reply(response.text or ""),
                                lang,
                                client=client,
                                model_name=MODEL_NAME,
                            )
                            guarded_text = guard_unconfirmed_mutation_reply(
                                fixed_txt,
                                mutating_succeeded=mutating_succeeded,
                                lookup_ran=lookup_ran,
                                lang=lang,
                            )
                            reply_text = guards.screen_output(
                                "S3",
                                "mcp-cli",
                                guarded_text,
                                {"system_instruction": config.system_instruction},
                            )["reply"]
                            print(f"Agent: {reply_text}", flush=True)
                            break

                        tool_response_parts = []
                        for fc in function_calls:
                            tool_name = fc.name
                            tool_args = dict(fc.args) if fc.args else {}
                            print(f"[tool] {tool_name}({json.dumps(mask_args_for_log(tool_args))})", flush=True)
                            if tool_name == "search_clinic_docs":
                                print(f"Searching our clinic information: {tool_args.get('query', '')}", flush=True)

                            if tool_name == "book_slot":
                                typed_name, typed_err = patient_typed_name(tool_args.get("patient_name"), patient_msgs)
                                if typed_err:
                                    tool_response_parts.append(
                                        types.Part.from_function_response(
                                            name=tool_name,
                                            response={"error": typed_err},
                                        )
                                    )
                                    continue
                                tool_args["patient_name"] = typed_name

                            if tool_name == "book_slot":
                                typed_phone, phone_err = resolve_session_phone(tool_args.get("phone"), patient_msgs, session_phones)
                                if phone_err:
                                    tool_response_parts.append(
                                        types.Part.from_function_response(
                                            name=tool_name,
                                            response={"error": phone_err},
                                        )
                                    )
                                    continue
                                tool_args["phone"] = typed_phone

                            if tool_name in ("find_my_appointments", "cancel_appointment", "reschedule_appointment"):
                                typed_phone, clean_ref, cred_err = verify_lookup_credentials(
                                    tool_args.get("phone"),
                                    tool_args.get("ref_id"),
                                    patient_msgs,
                                    session_phones,
                                )
                                if cred_err:
                                    tool_response_parts.append(
                                        types.Part.from_function_response(
                                            name=tool_name,
                                            response={"error": cred_err},
                                        )
                                    )
                                    continue
                                tool_args["phone"] = typed_phone
                                tool_args["ref_id"] = clean_ref

                            confirmed = True
                            mcp_tool = tool_map.get(tool_name)
                            if mcp_tool is not None and not is_read_only_tool(mcp_tool):
                                print(
                                    f"Action: {tool_name} with {json.dumps(mask_args_for_log(tool_args))}",
                                    flush=True,
                                )
                                print("Patient, confirm? yes/no", flush=True)
                                try:
                                    confirm = input().strip().lower()
                                except EOFError:
                                    confirm = ""
                                confirmed = confirm in ("yes", "haan")

                                if not confirmed:
                                    print(
                                        f"[blocked] {tool_name} was NOT sent to the server",
                                        flush=True,
                                    )
                                    tool_response_parts.append(
                                        types.Part.from_function_response(
                                            name=tool_name,
                                            response={
                                                "error": (
                                                    "Patient DECLINED this action. "
                                                    "Nothing was booked, changed, or cancelled."
                                                )
                                            },
                                        )
                                    )
                                    continue

                            _chk = guards.check_tool_call("S3", "mcp-cli", tool_name, tool_args, confirmed=confirmed)
                            if not _chk["allowed"]:
                                tool_response_parts.append(
                                    types.Part.from_function_response(
                                        name=tool_name,
                                        response={"error": _chk["reply"]},
                                    )
                                )
                                continue

                            result = await session.call_tool(tool_name, tool_args)
                            result_text = extract_tool_text(result)
                            print(
                                f"[result] is_error={result.is_error} {guards.redact_text(result_text)}",
                                flush=True,
                            )

                            if result.is_error:
                                payload = {"error": result_text or "Tool execution failed."}
                            else:
                                try:
                                    payload = json.loads(result_text)
                                    if not isinstance(payload, dict):
                                        payload = {"result": payload}
                                except (json.JSONDecodeError, TypeError):
                                    payload = {"result": result_text}
                            if tool_name in ("find_my_appointments", "cancel_appointment", "reschedule_appointment"):
                                found_ok = (not result.is_error) and isinstance(payload, dict) and bool(payload.get("success")) and (payload.get("count", 1) > 0)
                                guards.record_lookup_result("S3:mcp-cli", found_ok)
                                if tool_args.get("ref_id"):
                                    guards.record_lookup_result(f"ref:{guards.normalize_text(tool_args['ref_id'])}", found_ok)
                                if tool_args.get("phone"):
                                    guards.record_lookup_result(f"phone:{tool_args['phone']}", found_ok)
                                if tool_name == "find_my_appointments" and found_ok:
                                    lookup_ran = True
                            if tool_name in guards.NEEDS_YES and isinstance(payload, dict) and payload.get("success") is True:
                                mutating_succeeded = True
                                last_mut_info = (tool_name, dict(tool_args), dict(payload))
                            payload = guards.screen_tool_result("S3", "mcp-cli", payload)

                            tool_response_parts.append(
                                types.Part.from_function_response(
                                    name=tool_name,
                                    response=payload,
                                )
                            )

                        contents.append(types.Content(role="user", parts=tool_response_parts))
                    else:
                        print("Agent: Reached maximum tool turns for this message.", flush=True)
                except Exception as exc:
                    if not is_gemini_transient_error(exc):
                        raise
                    if mutating_succeeded and last_mut_info is not None:
                        m_act, m_args, m_res = last_mut_info
                        fallback_msg = build_action_status_reply(m_act, m_res, m_args, lang=lang)
                        safe_fb = guards.screen_output(
                            "S3",
                            "mcp-cli",
                            fallback_msg,
                            {"system_instruction": config.system_instruction},
                        )["reply"]
                        print(f"Agent: {safe_fb}", flush=True)
                    else:
                        del contents[init_len:]
                        print(f"Agent: {friendly_gemini_busy_reply(lang=lang)}", flush=True)


def main() -> None:
    asyncio.run(run_chat())


if __name__ == "__main__":
    main()

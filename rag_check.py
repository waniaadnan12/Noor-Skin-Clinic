"""RAG accuracy check over clinic_docs (pure local by default, or --via-mcp over stdio)."""

import argparse
import asyncio
import json
import os
import sys
import tempfile

import clinic_rag


TESTS = [
    ("1", "What are your timings?", "About Noor Skin Clinic and timings"),
    ("2", "kitne baje khulta hai", "About Noor Skin Clinic and timings"),
    ("3", "Sunday ko open hai?", "About Noor Skin Clinic and timings"),
    ("4", "how much is the fee", "Fees and payment"),
    ("5", "fees kitni hai", "Fees and payment"),
    ("6", "can I pay by card", "Fees and payment"),
    ("7", "how do I cancel my appointment", "Booking, cancelling and rescheduling"),
    ("8", "main late ho gaya", "Booking, cancelling and rescheduling"),
    ("9", "what should I bring on my first visit", "Your first visit"),
    ("10", "clinic ka address kya hai", "Location and contact"),
    ("11", "parking available hai?", "Location and contact"),
    ("N1", "do you do laser hair removal", None),
    ("N2", "which insurance companies do you accept", None),
]


def _normalize_pieces(res: dict) -> list[tuple[str, str, str]]:
    pieces = res.get("pieces") or []
    return [
        (str(p.get("title", "")), str(p.get("heading", "")), str(p.get("text", "")))
        for p in pieces
        if isinstance(p, dict)
    ]


def _print_table(results: list[tuple[str, str, str | None, dict]]) -> int:
    print(f"{'#':<4} {'Question':<40} {'Top Hit (Title / Heading)':<48} {'Expected':<36} {'Result'}")
    print("-" * 140)

    pos_pass = 0
    neg_pass = 0
    for tid, q, expected, res in results:
        pieces = res.get("pieces") or []
        if pieces:
            top = pieces[0]
            top_title = top.get("title", "")
            top_head = top.get("heading", "")
            hit_str = f"{top_title} / {top_head}"
        else:
            top_title = ""
            hit_str = "(no result)"

        if expected is None:
            ok = res.get("count", 0) == 0
            if ok:
                neg_pass += 1
            exp_str = "(no result)"
        else:
            ok = (res.get("count", 0) > 0) and (top_title == expected)
            if ok:
                pos_pass += 1
            exp_str = expected

        status = "PASS" if ok else "FAIL"
        print(f"{tid:<4} {q:<40} {hit_str[:46]:<48} {exp_str:<36} {status}")

    print(f"\nFound the right document: {pos_pass} of 11")
    print(f"Correctly found nothing: {neg_pass} of 2")
    return 0 if (pos_pass == 11 and neg_pass == 2) else 1


async def _run_mcp_searches(err_file) -> list[dict]:
    from mcp.client.session import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    server_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clinic_server.py")
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[server_path],
    )
    out: list[dict] = []
    async with stdio_client(server_params, errlog=err_file) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            for _tid, q, _expected in TESTS:
                res = await session.call_tool("search_clinic_docs", {"query": q})
                txt = res.content[0].text if res.content else "{}"
                if res.is_error:
                    out.append({"success": False, "count": 0, "pieces": [], "error": txt})
                else:
                    try:
                        parsed = json.loads(txt)
                        out.append(parsed if isinstance(parsed, dict) else {"count": 0, "pieces": []})
                    except Exception:
                        out.append({"count": 0, "pieces": []})
    return out


def _run_via_mcp() -> int:
    local_results = [(tid, q, expected, clinic_rag.search_clinic_docs(q)) for tid, q, expected in TESTS]

    async def _runner():
        with tempfile.NamedTemporaryFile(mode="w+", encoding="utf-8", delete=True) as err_file:
            return await asyncio.wait_for(_run_mcp_searches(err_file), timeout=60)

    mcp_raw = asyncio.run(_runner())
    mcp_results = [(tid, q, expected, res) for (tid, q, expected), res in zip(TESTS, mcp_raw)]
    exit_code = _print_table(mcp_results)

    same = all(
        _normalize_pieces(loc_res) == _normalize_pieces(mcp_res)
        for (_, _, _, loc_res), (_, _, _, mcp_res) in zip(local_results, mcp_results)
    )
    print(f"Same results as local search: {'yes' if same else 'no'}")
    if not same:
        exit_code = 1
    return exit_code


def main() -> int:
    parser = argparse.ArgumentParser(description="Noor Skin Clinic RAG accuracy check")
    parser.add_argument("--via-mcp", action="store_true", help="Run checks through clinic_server.py over MCP stdio")
    args = parser.parse_args()

    if args.via_mcp:
        return _run_via_mcp()

    local_results = [(tid, q, expected, clinic_rag.search_clinic_docs(q)) for tid, q, expected in TESTS]
    return _print_table(local_results)


if __name__ == "__main__":
    sys.exit(main())

"""Pure-local RAG accuracy check over clinic_docs (no LLM, no network)."""

import sys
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


def main() -> int:
    print(f"{'#':<4} {'Question':<40} {'Top Hit (Title / Heading)':<48} {'Expected':<36} {'Result'}")
    print("-" * 140)

    pos_pass = 0
    neg_pass = 0
    for tid, q, expected in TESTS:
        res = clinic_rag.search_clinic_docs(q)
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


if __name__ == "__main__":
    sys.exit(main())

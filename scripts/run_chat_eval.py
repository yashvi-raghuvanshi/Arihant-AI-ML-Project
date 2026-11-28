"""Run chat_eval.yaml against the RUNNING API with the real LLM.

    uvicorn app.main:app --host 127.0.0.1 --port 8000      # with GEMINI_API_KEY in .env
    python scripts/run_chat_eval.py --portfolio-id <id>     # upload a sample portfolio first
"""
import argparse
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.llm.evaluation import check_case, load_cases  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--portfolio-id", required=True)
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    passed = 0
    cases = load_cases()
    for case in cases:
        r = requests.post(f"{args.api}/v1/portfolios/{args.portfolio_id}/chat",
                          json={"message": case["question"], "history": []}, timeout=60)
        if r.status_code != 200:
            print(f"#{case['id']:>2} ERROR {r.status_code} {r.text[:120]}")
            continue
        res = r.json()
        fails = check_case(case, res)
        passed += not fails
        print(f"#{case['id']:>2} {'PASS' if not fails else 'FAIL'} [{res['source']}] {case['question']}")
        for f in fails:
            print(f"      - {f}")
        if fails:
            print(f"      answer: {res['answer'][:200]}")
    print(f"\n{passed}/{len(cases)} passed")


if __name__ == "__main__":
    main()

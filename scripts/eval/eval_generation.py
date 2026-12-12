"""
Answer evaluation (the "G" of RAG): are the bot's answers faithful to the places it was given, and do they answer the
question? The retrieval evaluation (eval_run.py) only checks which places are found; this checks what the AI writes.

A stronger model than the one that answers (the judge, default Gemini 3.6 Flash) reads the question, exactly the
place data the bot was given, and the answer, then
  * splits the answer into its factual claims and marks each one supported or not by that data
    -> faithfulness = supported claims / claims (1.0 for an answer with no claims)
  * rates how well it answers the question, 1-5 -> relevance = (rating - 1) / 4
(the RAGAS idea of faithfulness and answer relevance, with an LLM judge).

Two kinds of answers:
  search    the 160 questions of data/eval/queries.csv: search (as the app does) + the AI's answer over the top 5
            (the demo page's answer)
  followup  questions about places already shown ("which one is the cheapest?", "is number 2 open now?",
            "what's on the menu of the first one?"), answered by llm.answer_followup as in the chat

  venv/bin/python scripts/eval/eval_generation.py                    # all; ~25 min on the free Gemini tier
  venv/bin/python scripts/eval/eval_generation.py --limit 20 --followups 10
writes results/eval_generation.csv (one row per answer, with the judge's unsupported claims) and
results/eval_generation_summary.csv (means with 95% bootstrap intervals). Answers and verdicts are cached in
results/eval_generation_cache.jsonl, so a run that stops continues where it was. The free Gemini tier allows only 20
calls a day per stronger model (the judges): a run stops after 3 busy judges in a row and grades ~40 answers a day;
--judge takes other model ids (e.g. a paid key, or ollama:... for a local judge).
"""
import argparse
import hashlib
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from food_search import llm as L  # noqa: E402
from food_search import search as S  # noqa: E402

CACHE = ROOT / "results/eval_generation_cache.jsonl"
FOLLOWUPS = {
    "en": ["which one is the cheapest?", "is number 2 open now?", "what's on the menu of the first one?",
           "which one has the best rating?", "what's the phone number of number 3?"],
    "kh": ["មួយណាថោកជាងគេ?", "លេខ២ បើកឥឡូវទេ?", "ហាងទីមួយមានម្ហូបអ្វីខ្លះ?"],
}
GAP_S = 4.5                       # between AI calls: the free Gemini tier allows ~15 a minute

DEFAULT_JUDGES = "gemini:gemini-3.6-flash,gemini:gemini-3.5-flash"
JUDGE_PROMPT = """You check the answers of a food-guide chatbot for Cambodia. The bot was given only the PLACES below \
and had to answer the QUESTION from them.

QUESTION: {question}

PLACES (everything the bot was given):
{places}

ANSWER: {answer}

1. Split ANSWER into its factual claims: that a place serves something, a price, opening hours, a distance, a phone \
number, a rating, that a place is the cheapest / closest / open, that nothing matches. For each claim, "supported" is \
true if PLACES states it or it follows directly from PLACES, false if it is invented, wrong, or not in PLACES. A list \
number ("1. Costa") is not a claim. A claim that the data does NOT have something ("our data has no hours for these \
places", "no price is listed") is supported when PLACES gives that value as unknown or none for those places.
2. "relevance": 1 to 5, how well ANSWER answers QUESTION (5 = fully and directly, 3 = partly, 1 = not at all). An \
honest "nothing matches" or "our data does not say" is relevant when PLACES really has nothing that fits.
Reply with JSON only: {{"claims": [{{"claim": "...", "supported": true}}], "relevance": 5, "reason": "one short sentence"}}"""


def load_cache() -> dict:
    out = {}
    if CACHE.exists():
        for line in CACHE.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out[row["key"]] = row
    return out


CACHE_LOCK = Lock()


def save(row):
    with CACHE_LOCK, CACHE.open("a") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def ask(prompt, model_ids, json_mode=False):
    """One AI call, with waits when the free tier is busy; model_ids = one id or a list tried in order.
    Returns (text, model id) or (None, None)."""
    for wait in (GAP_S, 30, 60):
        time.sleep(wait)
        for model_id in [model_ids] if isinstance(model_ids, str) else model_ids:
            try:
                text, m = L.complete(prompt, model_id, json_mode=json_mode, max_models=1, timeout_s=60)
                return text, m["id"]
            except L.NoModelAnswered:
                continue
    return None, None


def judge(question, places, answer, judge_ids) -> dict:
    text, judge_id = ask(JUDGE_PROMPT.format(question=question, places=places, answer=answer), judge_ids, json_mode=True)
    if text is None:
        return {}
    try:
        v = json.loads(text[text.find("{"):text.rfind("}") + 1])
    except ValueError:
        return {}
    return score_verdict(v, judge_id)


def score_verdict(v, judge_id):
    if not isinstance(v, dict) or not isinstance(v.get("claims"), list):
        return {}
    claims = v["claims"]
    if any(not isinstance(c, dict) or not isinstance(c.get("supported"), bool) for c in claims):
        return {}
    supported = sum(c["supported"] for c in claims)
    rel = v.get("relevance")
    if type(rel) is not int or not 1 <= rel <= 5:
        return {}
    return {"claims": len(claims), "supported": supported,
            "faithfulness": supported / len(claims) if claims else 1.0,
            "relevance": (rel - 1) / 4, "relevance_1_5": rel,
            "unsupported": " | ".join(str(c.get("claim")) for c in claims if not c.get("supported")),
            "reason": str(v.get("reason") or ""), "judge": judge_id}


def prompt_places(prompt) -> str:
    """The RESULTS part of the answer prompt: exactly the place data the bot was given."""
    return prompt.split("RESULTS:\n", 1)[1] if "RESULTS:\n" in prompt else prompt


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", default=str(ROOT / "data/eval/queries.csv"))
    ap.add_argument("--limit", type=int, default=0, help="only the first N search questions")
    ap.add_argument("--followups", type=int, default=40, help="follow-up questions to grade")
    ap.add_argument("--model", default=None, help="the answering model id (default: the app's default)")
    ap.add_argument("--judge", default=DEFAULT_JUDGES,
                    help="the grading model id(s), tried in order (stronger than the answering model). A different judge only grades answers that have no grade yet; every row keeps the id of the judge that graded it")
    ap.add_argument("--workers", type=int, choices=range(1, 9), default=1,
                    help="concurrent independent evaluation cases (default 1)")
    ap.add_argument("--answers-only", action="store_true", help="save answers and evidence for later grading")
    args = ap.parse_args()
    S.init()
    model = args.model or L.DEFAULT_MODEL_ID
    judges = [j.strip() for j in args.judge.split(",") if j.strip()]
    if not judges or any(j not in L.MODELS_BY_ID for j in judges):
        sys.exit(f"--judge {args.judge}: use ids from LLM_MODELS: {list(L.MODELS_BY_ID)}")
    q = pd.read_csv(args.queries)
    if args.limit:
        q = q.head(args.limit)
    exp_path = ROOT / "data/eval/expansions.json"
    expansions = json.loads(exp_path.read_text()) if exp_path.exists() else {}
    cache, rows, follow_left = load_cache(), [], args.followups
    geo = {}
    hour_now = L._hour_now()
    cases = []
    for question, lang in zip(q["query"], q["lang"]):
        near = S.parse_query_filters(question)[1].get("near")
        if near and near != "me" and near not in geo:
            geo[near] = S.geocode_place(near)
        exp = (expansions.get(question) or {}) if (L.RAG_FUSION or L.RAG_HYDE) else {}
        top = S.search_with_retry(question, S.TOP_K, geo.get(near), exp.get("variants"), exp.get("hyde"))
        cases.append((question, lang, top, ""))
        if follow_left and len(top) >= 3:
            msg = FOLLOWUPS[lang][follow_left % len(FOLLOWUPS[lang])]
            cases.append((question, lang, top, msg))
            follow_left -= 1

    def grade_case(case):
        question, lang, top, msg = case
        kind = "followup" if msg else "search"
        prompt = L.build_prompt(question, top, lang)
        places = prompt_places(prompt) if len(top) else "(none: the search found nothing)"
        if msg:
            places = "\n".join(L.place_facts(n, r, hour_now) for n, (_, r) in enumerate(top.iterrows(), 1))
        # Resume only when the model, evidence and grading instructions still match.
        version = hashlib.sha256(json.dumps([prompt, places, model, DEFAULT_JUDGES.split(","), JUDGE_PROMPT],
                                             ensure_ascii=False).encode()).hexdigest()
        key = f"{kind}|{question}|{msg}|{version}"
        row = cache.get(key)
        if row is None:
            if msg:
                shown = "; ".join(f"{n}. {r.name}" for n, r in enumerate(top.itertuples(), 1))
                history = [{"role": "user", "text": question},
                           {"role": "assistant", "text": f"{L.search_lead(top, lang)} Places shown: {shown}"}]
                out = L.answer_followup(msg, history, top, None, model)
                answer, provider = out["text"], out["provider"]
                used = out["model"] or provider
            elif len(top):
                answer, used = ask(prompt, model)
                if answer is None:
                    return None
                answer, provider = L.as_sentences(answer), used.partition(":")[0]
            else:
                answer, used, provider = L.no_match(lang, top), "no-results", "no-results"
            row = {"key": key, "kind": kind, "question": question, "followup": msg, "lang": lang,
                   "answer": answer, "model": used, "provider": provider, "n_places": len(top), "places": places}
            save(row)
        if not args.answers_only and "faithfulness" not in row:
            verdict = judge(msg or question, places, row["answer"], judges)
            if not verdict:
                return None
            row.update(verdict)
            save(row)
        return row

    # Modest batches bound outstanding calls and allow an early stop on sustained quota failures.
    consecutive_failures = 0
    with ThreadPoolExecutor(max_workers=args.workers) as workers:
        for start in range(0, len(cases), args.workers):
            for row in workers.map(grade_case, cases[start:start + args.workers]):
                if row is None:
                    consecutive_failures += 1
                else:
                    consecutive_failures = 0
                    rows.append(row)
                    action = "Prepared" if args.answers_only else "Graded"
                    print(f"{action} {len(rows)}/{len(cases)}: {row['kind']} {row['question']}", flush=True)
            if consecutive_failures >= max(3, args.workers):
                break
    if args.answers_only:
        if len(rows) < len(cases):
            sys.exit(f"Only prepared {len(rows)} of {len(cases)} answers")
        snapshot = ROOT / "results/eval_generation_answers.jsonl"
        with snapshot.open("w", encoding="utf-8") as stream:
            for row in rows:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
        return
    if not rows:
        sys.exit("nothing graded (the models were busy): run it again later, finished answers are kept")
    write_report(rows)
    if len(rows) != len(cases):
        sys.exit(f"Evaluation incomplete: {len(rows)}/{len(cases)} graded. Re-run to resume.")


def write_report(rows, suffix=""):
    per = pd.DataFrame(rows)
    per.drop(columns=["key", "places"], errors="ignore").to_csv(ROOT / f"results/eval_generation{suffix}.csv", index=False)
    rng = np.random.default_rng(0)
    summary = {}
    groups = [("all", per)] + [(k, g) for k, g in per.groupby("kind")] + \
             [(f"followup ({p})", g) for p, g in per[per.kind == "followup"].groupby("provider")]
    if per["judge"].nunique() > 1:      # graded by more than one judge: report each judge's share separately
        groups += [(f"judge {j}", g) for j, g in per.groupby("judge")]
    for name, g in groups:
        res = {"answers": len(g)}
        for m in ("faithfulness", "relevance"):
            v = g[m].dropna().to_numpy(dtype=float)
            boots = [rng.choice(v, len(v)).mean() for _ in range(2000)]
            res[m] = round(v.mean(), 3)
            res[m + " 95% CI"] = f"{np.percentile(boots, 2.5):.2f}-{np.percentile(boots, 97.5):.2f}"
        res["fully faithful"] = round((g["faithfulness"] == 1).mean(), 3)
        res["claims"] = int(g["claims"].sum())
        res["unsupported claims"] = int((g["claims"] - g["supported"]).sum())
        summary[name] = res
    table = pd.DataFrame(summary).T
    table.to_csv(ROOT / f"results/eval_generation_summary{suffix}.csv")
    print("\n" + table.to_string())
    bad = per[per["faithfulness"] < 1]
    if len(bad):
        print("\nanswers with an unsupported claim:")
        for r in bad.itertuples():
            print(f"- {r.question}{' / ' + r.followup if r.followup else ''}: {r.unsupported}")


if __name__ == "__main__":
    main()

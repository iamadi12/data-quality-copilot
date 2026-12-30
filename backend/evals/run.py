"""Score the two parts that can be wrong: suggested rules and answers.

Run from the backend folder:  python -m evals.run
Set the LLM_* variables first to score a model instead of the built-in parser."""
import json
from collections import Counter
from pathlib import Path

from app import pipeline
from app.ask import CannotAnswer, answer
from app.guard import check
from app.ingest import load_csv
from app.llm import LLM
from app.store import Store
from app.suggest import suggest

HERE = Path(__file__).parent


def same(got: list, want: list, first_row: bool) -> bool:
    def norm(rows):
        return sorted(
            tuple(f"{float(v):.2f}" if isinstance(v, (int, float)) else str(v) for v in r) for r in rows
        )
    return norm(got[:1]) == norm(want[:1]) if first_row else norm(got) == norm(want)


def score(verbose: bool = True) -> dict:
    store, llm = Store(":memory:"), LLM()
    ds = load_csv(store, "orders.csv", (HERE / "orders.csv").read_bytes())
    profile = store.dataset(ds)["profile"]
    rules, _ = suggest(store, llm, ds, profile)
    pipeline.run(store, ds, profile, rules)

    truth = {int(k): v for k, v in json.loads((HERE / "orders_truth.json").read_text()).items()}
    held = {r["_row"] for r in store.rows(f"SELECT _row FROM held_{ds}")}
    caught = held & truth.keys()
    by_kind = {k: [sum(truth[r] == k for r in caught), n] for k, n in Counter(truth.values()).items()}

    right, wrong, refused = [], [], []
    for item in json.loads((HERE / "questions.json").read_text()):
        try:
            got = answer(store, llm, ds, profile, item["q"])["rows"]
        except CannotAnswer:
            (right if item["gold"] is None else refused).append(item["q"])
            continue
        if item["gold"] is None:
            wrong.append(item["q"])
            continue
        want = [list(r.values()) for r in store.rows(check(item["gold"], f"silver_{ds}"))]
        (right if same(got, want, item.get("first_row", False)) else wrong).append(item["q"])

    result = {
        "mode": llm.model if llm.ready else "no model",
        "planted": len(truth), "caught": len(caught), "false_alarms": len(held - truth.keys()),
        "by_kind": by_kind, "right": len(right), "wrong": wrong, "refused": refused,
    }
    if verbose:
        print(f"Mode: {result['mode']}")
        print(f"Bad rows caught: {len(caught)}/{len(truth)}, good rows held by mistake: {result['false_alarms']}")
        for kind, (hit, n) in by_kind.items():
            print(f"  {kind}: {hit}/{n}")
        print(f"Questions right: {len(right)}, wrong: {len(wrong)}, said it could not answer: {len(refused)}")
        for q in wrong:
            print(f"  WRONG: {q}")
        for q in refused:
            print(f"  could not answer: {q}")
    return result


if __name__ == "__main__":
    score()

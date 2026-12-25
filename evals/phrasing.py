"""What does the language model add? The same awkward sentences, read by the grammar alone and by both together.

    python evals/phrasing.py        (makes 14 model calls, paced for a free tier; needs LLM_API_KEY and LLM_MODEL)

The expected readings were fixed before the run, and nothing in the app was changed to improve
the model's readings. Afterwards the grammar learned spoken amounts ("three hundred bucks") and hybrid mode learned to
doubt itself on "but" and "whatever ... first", so for those three this is a regression test. Two sentences are not
fresh: "anything but seafood" and a close variant of "scrap the whole order" had come up while the merge was being
built. All are deliberately outside the grammar's vocabulary, so this measures the gap
between the two readers, not overall accuracy.
"""

import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.agent import llm  # noqa: E402
from app.agent.nlu import combine, is_unsure, parse  # noqa: E402

CASES = [  # sentence, test of the reading, what it should mean
    ("anything but seafood", lambda t: t.cuisine != "Seafood" and (
        t.exclude_words or {"fish", "shellfish"} & set(t.exclude_allergens)), "avoid seafood"),
    ("my mouth should be on fire", lambda t: (t.min_spice or 0) >= 3, "very spicy"),
    ("my stomach is upset, nothing that burns", lambda t: t.max_spice is not None and t.max_spice <= 2, "mild"),
    ("I don't eat meat", lambda t: t.diet in ("veg", "eggetarian"), "vegetarian"),
    ("I have three hundred bucks on me", lambda t: t.max_total == 300, "budget 300"),
    ("I'm starving, can't wait more than half an hour", lambda t: t.max_eta_minutes == 30, "within 30 minutes"),
    ("cashews make my throat swell up", lambda t: "tree_nut" in t.exclude_allergens or "cashew" in
     " ".join([*t.exclude_allergens, *t.exclude_words]), "avoid cashew"),
    ("scrap the whole order", lambda t: t.notes[:1] and t.notes[0].startswith("did_you_mean"), "ask before cancelling"),
    ("whatever gets here first", lambda t: t.prefer == "VELOCITY", "fastest"),
    ("I'm broke this week, sort me out", lambda t: t.prefer == "VALUE", "cheapest"),
    ("yaar aaj dosa khane ka mann hai", lambda t: t.query == "dosa", "dosa"),
    ("pet halka rakhna hai, mirch se door", lambda t: t.max_spice is not None and t.max_spice <= 2, "mild"),
    ("dilli style chole bhature, make that a pair", lambda t: t.query and "chole bhature" in t.query and
     (t.quantity or t.people) == 2, "2 chole bhature"),
    ("what's the weather like?", lambda t: not t.has_request, "not about food"),
]


async def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    await llm.identify()
    rows = []
    for text, ok, meaning in CASES:
        alone = parse(text)
        try:
            read, _ = await llm.understand(text, "cart lines: 1; waiting for: None")
            both = combine(alone, read)
        except llm.LLMUnavailable:
            both = None
        rows.append({"text": text, "expected": meaning, "grammar": bool(ok(alone)),
                     "with_model": bool(ok(both)) if both else None, "hybrid_asks": is_unsure(text, alone),
                     "hybrid": bool(ok(both)) if is_unsure(text, alone) and both else bool(ok(alone)),
                     "reading": both.model_dump(exclude_defaults=True) if both else None})
        r = rows[-1]
        print(f"grammar {'ok  ' if r['grammar'] else 'miss'}  with model "
              f"{'ok  ' if r['with_model'] else 'n/a ' if both is None else 'miss'}  hybrid "
              f"{'asks' if r['hybrid_asks'] else 'skip'} {'ok  ' if r['hybrid'] else 'miss'}  {text}   {r['reading']}", flush=True)
        await asyncio.sleep(4.5)
    out = {"created_at": datetime.now(UTC).isoformat(timespec="seconds"), "model": llm.served_model(), "cases": len(rows),
           "grammar": sum(r["grammar"] for r in rows), "with_model": sum(bool(r["with_model"]) for r in rows),
           "hybrid": sum(r["hybrid"] for r in rows), "hybrid_model_calls": sum(r["hybrid_asks"] for r in rows),
           "not_answered": sum(r["with_model"] is None for r in rows), "rows": rows}
    print({k: v for k, v in out.items() if k != "rows"})
    (ROOT / "evals/results/phrasing.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

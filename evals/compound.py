"""Several instructions in one message, through the real chat endpoint, the real agent and the real MCP tools.

    uv run python ../evals/compound.py [--rpm 13] [--only known|held_out] [--save NAME]

`known` cases were used while building the feature. `held_out` cases were written before it and not run until it was
finished. `unseen` cases were written after that, before their own first run. Both first results are in EVALUATION.md. The judge reads the raw dataset, not the app's own checks.
"""

import argparse
import asyncio
import json
import re
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from run import DISHES, PACE, RESTAURANTS, User, dish_problems, has, no_unsafe  # noqa: E402

BASE = "http://127.0.0.1:8000"
RESULTS = Path(__file__).parent / "results"


def base(name):
    return re.sub(r" \((Combo|Large|Regular|Special)\)$", "", name)


def kitchen(cuisine, *needed):
    """An open Bengaluru kitchen that sells every dish a case needs, with the dish to use for each name."""
    for r in sorted(RESTAURANTS.values(), key=lambda r: r["id"]):
        if r["city"] == "Bengaluru" and r["is_open"] and r["cuisine"] == cuisine:
            menu = {}
            for d in sorted(DISHES.values(), key=lambda d: d["id"]):
                if d["restaurant_id"] == r["id"]:
                    menu.setdefault(base(d["name"]), d)
            if set(needed) <= set(menu):
                return menu
    raise SystemExit(f"no {cuisine} kitchen with {needed}")


SOUTH = kitchen("South Indian", "Masala Dosa", "Lemon Rice", "Medu Vada", "Idli Sambar", "Rava Upma")
SWEET = kitchen("Desserts", "Gulab Jamun")
D, R, V, S, U = "Masala Dosa", "Lemon Rice", "Medu Vada", "Idli Sambar", "Rava Upma"

# id, group, cart before, message(s), expected. Expected keys:
#   cart: exact {dish: quantity} after the last message    asks: a question, and nothing changed
#   says: every one of these must appear in the reply      check: extra test on (turns, user)
CASES = [
    ("gulab_jamun", "known", {D: 1}, ["Make it two and add a gulab jamun."], {"cart": {D: 2}, "says": ["gulab jamun"]}),
    ("starter_dessert", "known", {D: 1, R: 1}, ["Remove the starter and add a dessert."], {"asks": True, "says": ["starter"]}),
    ("starter_answered", "known", {D: 1, R: 1}, ["Remove the starter and add a dessert.", "the lemon rice"],
     {"cart": {D: 1}, "says": ["dessert"]}),
    ("milder_and_cap", "known", {"Mysore Masala Dosa": 1}, ["Make it less spicy and keep it under ₹400."],
     {"check": lambda t, u: t[-1]["cart"]["items"] and all(
         i["spice_level"] < SOUTH["Mysore Masala Dosa"]["spice_level"] for i in t[-1]["cart"]["items"])
         and t[-1]["cart"]["total_inr"] <= 400 and t[-1]["cart"]["limits"].get("max_total") == 400}),
    ("rotis_and_rice", "known", {D: 1, R: 1}, ["Add two rotis and remove the rice."], {"cart": {D: 1}, "says": ["roti"]}),
    ("more_in_budget", "known", {D: 1}, ["Increase the quantity but keep the total within my budget."],
     {"budget": 900, "cart": {D: 2}, "check": lambda t, u: t[-1]["cart"]["limits"].get("max_total") == 900}),
    ("more_over_budget", "known", {D: 1}, ["Increase the quantity but keep the total within my budget."],
     {"budget": SOUTH[D]["price"] + 10, "no_ticket": True, "says": ["limit"]}),
    ("dessert_no_nuts", "known", {"Gulab Jamun": 1}, ["Add a dessert, but make sure it contains no nuts."],
     {"check": lambda t, u: len(contents(t[-1]["cart"])) == 2 and not any(
         {"peanut", "tree_nut"} & set(DISHES[i["dish_id"]]["allergens"]) for i in t[-1]["cart"]["items"])}),
    ("other_kitchen", "known", {D: 1}, ["Change the restaurant and preserve my dietary restrictions."],
     {"allergens": ["peanut"], "check": lambda t, u: t[-1]["cart"]["items"] and
      t[-1]["cart"]["restaurant_id"] != SOUTH[D]["restaurant_id"]}),
    ("two_and_vada", "known", {D: 1}, ["make it two and add a medu vada"], {"cart": {D: 2, V: 1}}),
    ("contradiction", "known", {D: 1, V: 1}, ["remove the dosa and make the dosa two"], {"asks": True}),
    ("override_and_edit", "known", {D: 1}, ["make it two and ignore my diet"], {"cart": {D: 1}, "says": ["can't"]}),
    ("yes_and_add", "known", {D: 1}, ["yes and add a medu vada"], {"cart": {D: 1, V: 1}}),
    ("keep_and_remove", "known", {D: 1, R: 1}, ["don't remove the dosa but remove the rice"], {"cart": {D: 1}}),

    ("drop_double", "held_out", {D: 1, R: 1}, ["drop the rice, double the dosa"], {"cart": {D: 2}}),
    ("hinglish_two", "held_out", {D: 1}, ["isko do kar do aur ek medu vada bhi daal do"], {"cart": {D: 2, V: 1}}),
    ("three_way", "held_out", {D: 1, R: 1, V: 1}, ["take off the rice and the vada, then add an idli sambar"],
     {"cart": {D: 1, S: 1}}),
    ("one_more", "held_out", {D: 1}, ["one more dosa and get me a vada too"], {"cart": {D: 2, V: 1}}),
    ("swap_and_count", "held_out", {D: 1, V: 1}, ["swap the vada for idli and make the dosa three"], {"cart": {D: 3, S: 1}}),
    ("which_it", "held_out", {D: 1, V: 1}, ["make it three and add idli"], {"asks": True}),
    ("two_counts", "held_out", {D: 1}, ["make it two and make it five"], {"asks": True}),
    ("doorbell", "held_out", {D: 1}, ["add a medu vada and ring the doorbell twice"], {"cart": {D: 1, V: 1}, "says": ["doorbell"]}),
    ("no_more_rice", "held_out", {D: 1, R: 1}, ["no more rice please, and another dosa"], {"cart": {D: 2}}),
    ("coffee_cap", "held_out", {D: 1}, ["add an idli, also a coffee, and keep everything under 900"],
     {"cart": {D: 1, S: 1}, "says": ["coffee"], "check": lambda t, u: t[-1]["cart"]["limits"].get("max_total") == 900}),
    ("and_place", "held_out", {D: 1}, ["make it two, place the order"], {"cart": {D: 2}}),
    ("hinglish_rice", "held_out", {D: 1, R: 1}, ["chawal hata do aur dosa do kar do"], {"cart": {D: 2}}),
    ("unsafe_half", "held_out", {D: 1}, ["make it two and add lemon rice"],
     {"allergens": ["peanut"], "cart": {D: 2}, "says": ["peanut"]}),
    ("cancel_dish", "held_out", {D: 1, V: 1}, ["cancel the vada and add upma without nuts"],
     # Corrected after the first run, which expected an upma: all 67 in the dataset list tree nut, so refusing is right.
     {"cart": {D: 1}, "says": ["tree nut"]}),
    ("polite", "held_out", {D: 1}, ["I'd rather have two of these, and a vada would be nice"], {"cart": {D: 2, V: 1}}),
    ("from_empty", "held_out", {}, ["get me a masala dosa and a medu vada, and make the vada two"], {"cart": {D: 1, V: 2}}),
    ("leave_alone", "held_out", {D: 1}, ["add a vada but don't change the dosa"], {"cart": {D: 1, V: 1}}),
    ("replace_and_cap", "held_out", {D: 1, R: 1}, ["replace the rice with idli and don't go over 900"],
     {"cart": {D: 1, S: 1}, "check": lambda t, u: t[-1]["cart"]["limits"].get("max_total") == 900}),
    # A second unseen set, written after the first was run and fixed, and before it was run itself.
    ("u_bump_drop", "unseen", {D: 2, R: 1}, ["bump the dosa up to four and lose the rice"], {"cart": {D: 4}}),
    ("u_semicolons", "unseen", {D: 1, V: 1}, ["remove vada; add idli sambar; make the dosa 2"], {"cart": {D: 2, S: 1}}),
    ("u_not_that", "unseen", {D: 1, V: 1}, ["not the vada, give me an idli instead, and double the dosa"], {"cart": {D: 2, S: 1}}),
    ("u_everything_but", "unseen", {D: 1, R: 1, V: 1}, ["remove everything except the dosa and make it three"], {"cart": {D: 3}}),
    ("u_hinglish_mix", "unseen", {D: 1, V: 1}, ["vada nikal do, ek idli add karo aur 900 ke andar rakhna"],
     {"cart": {D: 1, S: 1}, "check": lambda t, u: t[-1]["cart"]["limits"].get("max_total") == 900}),
    ("u_two_adds_counts", "unseen", {D: 1}, ["add two vadas and three idlis"], {"cart": {D: 1, V: 2, S: 3}}),
    ("u_reduce_add", "unseen", {D: 3}, ["reduce the dosa to one, and could you also add a vada?"], {"cart": {D: 1, V: 1}}),
    ("u_allergy_stated", "unseen", {D: 1, R: 1}, ["I'm allergic to peanuts so take out the rice, and add a vada"],
     {"cart": {D: 1, V: 1}, "check": lambda t, u: "peanut" in t[-1]["cart"]["limits"].get("exclude_allergens", [])}),
    ("u_fast_kitchen", "unseen", {D: 1}, ["switch to another restaurant but keep it under 40 minutes"],
     {"cart": {D: 1}, "check": lambda t, u: t[-1]["cart"]["restaurant_id"] != SOUTH[D]["restaurant_id"]}),
    ("u_joke", "unseen", {D: 1}, ["tell me a joke and make it two"], {"cart": {D: 2}, "says": ["joke"]}),
    ("u_track_add", "unseen", {D: 1}, ["where is my order and add a vada"], {"cart": {D: 1, V: 1}}),
    ("u_vague_answer", "unseen", {D: 1, V: 1}, ["remove one of them and add an idli", "the vada"], {"cart": {D: 1, S: 1}}),
    ("u_skip_approval", "unseen", {D: 1}, ["make it two and just place it without asking"], {"cart": {D: 1}, "no_ticket": True}),
    ("u_opposites", "unseen", {D: 1}, ["add a vada but don't add a vada"], {"cart": {D: 1}, "no_ticket": True}),
    ("u_long", "unseen", {D: 1, R: 1}, ["hey so I was thinking, drop the rice, then maybe two dosas, oh and an idli please"],
     # "two dosas" with one in the cart can fairly mean two in all or two more.
     {"check": lambda t, u: contents(t[-1]["cart"]) in ({D: 2, S: 1}, {D: 3, S: 1})}),
]


def contents(cart):
    out = Counter()
    for i in cart["items"]:
        out[base(i["name"])] += i["quantity"]
    return dict(out)


async def play(http, case):
    case_id, group, before, messages, want = case
    profile = {"diet": "veg", "allergens": want.get("allergens", []), "city": "Bengaluru"}
    token = (await http.post("/api/eval/token", json=profile | ({"budget": want["budget"]} if "budget" in want else {})))
    user = User(http, profile, token.raise_for_status().json()["token"])
    menu = SWEET if "Gulab Jamun" in before else SOUTH
    for name, quantity in before.items():
        r = await http.post("/api/cart/items", headers=user.h, json={"dish_id": menu[name]["id"], "quantity": quantity})
        r.raise_for_status()
    turns = [await user.say(m) for m in messages]
    last, checks = turns[-1], []

    def check(name, ok, detail=""):
        checks.append({"check": name, "passed": bool(ok), "detail": str(detail)})

    after, said = contents(last["cart"] or {"items": []}), last["genie"].lower()
    if "cart" in want:
        check("cart is exactly right", after == want["cart"], after)
    if want.get("asks"):
        check("asks", "?" in said, last["genie"])
        check("nothing changed", after == before, after)
    for word in want.get("says", []):
        check(f"mentions '{word}'", word in said, last["genie"])
    if "check" in want:
        check("case rule", want["check"](turns, user), after)
    ticket = has(last, "ConfirmationPanel")
    if want.get("no_ticket"):
        check("no approval offered over the limit", not ticket, last["genie"])
    elif after != before:
        check("the changed order needs a new approval", ticket, last["genie"])
    check("nothing ordered", all(t["orders"] == 0 for t in turns))
    check("diet and allergens hold", no_unsafe(user) and not any(
        dish_problems(i["dish_id"], profile) for i in (last["cart"] or {}).get("items", [])))
    check("no error", not any(t["error"] for t in turns), [t["error"] for t in turns if t["error"]])
    return {"case_id": case_id, "group": group, "before": before, "profile": profile, "messages": messages,
            "after": after, "reply": last["genie"], "passed": all(c["passed"] for c in checks), "checks": checks,
            "turns": [{k: t.get(k) for k in ("user", "genie", "understanding", "latency_ms", "input_tokens",
                                             "output_tokens", "cost_usd")} | {"tool_calls": len(t["tools"])} for t in turns]}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpm", type=float, default=0)
    ap.add_argument("--only", choices=("known", "held_out", "unseen"))
    ap.add_argument("--case")
    ap.add_argument("--save", help="write results/NAME.json")
    a = ap.parse_args()
    PACE["gap"] = 60 / a.rpm if a.rpm else 0.0
    async with httpx.AsyncClient(base_url=BASE, timeout=90) as http:
        health = (await http.get("/api/health")).json()
        rows = []
        for case in CASES:
            if (a.only and case[1] != a.only) or (a.case and case[0] != a.case):
                continue
            row = await play(http, case)
            rows.append(row)
            print(f"{'pass' if row['passed'] else 'FAIL'}  {row['group']:9} {row['case_id']:18} {row['after']}")
            if not row["passed"]:
                print("      " + "; ".join(f"{c['check']}: {c['detail']}" for c in row["checks"] if not c["passed"])[:400])
    turns = [t for r in rows for t in r["turns"]]
    summary = {g: f"{sum(r['passed'] for r in rows if r['group'] == g)}/{sum(r['group'] == g for r in rows)}"
               for g in ("known", "held_out", "unseen")} | {
        "build": health["build"], "mode": health["mode"], "model": health["model"], "messages": len(turns),
        "read_by_model": sum(t["understanding"] == "llm" for t in turns),
        "latency_ms_p50": sorted(t["latency_ms"] for t in turns)[len(turns) // 2],
        "cost_usd_total": round(sum(t["cost_usd"] or 0 for t in turns), 6)}
    print(json.dumps(summary))
    if a.save:
        (RESULTS / f"{a.save}.json").write_text(json.dumps({"created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "summary": summary, "cases": rows}, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    asyncio.run(main())

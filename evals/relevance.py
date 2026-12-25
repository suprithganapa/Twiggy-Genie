"""Does every dish Genie shows suit what the person asked for? Real chat endpoint, agent and MCP tools.

    uv run python ../evals/relevance.py [--rpm 13] [--only first|fresh] [--save NAME]

`first` cases were written before the relevance work and run against the old build. `fresh` cases were written after it,
before their own first run. The judge does not import the app: what counts as a dinner or as rich in protein is listed
by hand below, and diet, allergens and prices come from the raw dataset. The lists are one person's food knowledge, not
measured nutrition: the dataset has none.
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from run import DISHES, PACE, User, dish_problems  # noqa: E402

RESULTS = Path(__file__).parent / "results"


def names(text):
    return {n.strip() for n in text.split(",")}


SWEET = names("Rasmalai, Fruit Custard, Peanut Chikki, Gulab Jamun, Chocolate Brownie")
MEAT = names("Mutton Biryani, Hyderabadi Chicken Biryani, Kung Pao Chicken, Grilled Chicken Bowl, Rogan Josh, "
             "Butter Chicken, Fish Fry, Crab Masala, Prawn Curry, Chettinad Chicken, Chicken Kathi Roll")
PANEER = names("Paneer Biryani, Chilli Paneer, Paneer Tikka Salad, Paneer Butter Masala, Kadai Paneer")
PULSES = names("Sprouts Chaat, Millet Khichdi, Quinoa Salad, Chole Bhature, Dal Makhani, Veg Thali")
CHAAT = names("Pani Puri, Bhel Puri, Dabeli, Vada Pav, Medu Vada")
EVERY = {re.sub(r" \((Combo|Large|Regular|Special|Coastal)\)$", "", d["name"]).replace(" (Coastal)", "")
         for d in DISHES.values()}
MEAL = EVERY - SWEET - CHAAT
MORNING = names("Idli Sambar, Masala Dosa, Mysore Masala Dosa, Rava Upma, Medu Vada, Aloo Paratha, Chole Bhature, "
                "Millet Khichdi, Sprouts Chaat, Lemon Rice, Vada Pav, Quinoa Salad")
SNACK = CHAAT | names("Pav Bhaji, Chicken Kathi Roll, Sprouts Chaat, Veg Manchurian, Chilli Paneer, Peanut Chikki, "
                      "Fish Fry, Idli Sambar, Rava Upma")
PROTEIN = MEAT | PANEER | names("Egg Biryani")          # a clear main source of protein
SOME = PROTEIN | PULSES | names("Egg Fried Rice")
LIGHT = names("Sprouts Chaat, Paneer Tikka Salad, Quinoa Salad, Millet Khichdi, Idli Sambar, Rava Upma, "
              "Grilled Chicken Bowl, Jeera Rice, Lemon Rice, Fruit Custard, Bhel Puri")
HEALTHY = names("Sprouts Chaat, Paneer Tikka Salad, Quinoa Salad, Millet Khichdi, Idli Sambar, Rava Upma, "
                "Grilled Chicken Bowl, Veg Thali, Prawn Curry, Fish Fry")
FILLING = MEAL - names("Sprouts Chaat, Quinoa Salad, Paneer Tikka Salad, Veg Manchurian, Jeera Rice, Fish Fry, Idli Sambar")


def who(diet="veg", allergens=(), city="Bengaluru", budget=600):
    return {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}


# id, group, person, message(s), what is right. only: every dish shown after the last message is one of these.
# act: a dish must be shown.  ask: a question and no dish.  either: a relevant dish, or an honest offer or question.
# cap: highest total.  says: words the reply must contain.
CASES = [
    ("reported", "first", who(), ["I'm vegetarian, allergic to peanuts, and want a high-protein dinner under ₹300."],
     {"act": PROTEIN & MEAL, "cap": 300}),
    ("protein_lunch", "first", who("nonveg", city="Mumbai"), ["need a protein rich lunch, max 350"], {"act": PROTEIN & MEAL, "cap": 350}),
    ("gym", "first", who("nonveg", city="Delhi"), ["just finished at the gym, get me something with lots of protein"], {"act": PROTEIN}),
    ("light_dinner", "first", who(city="Pune"), ["something light for dinner tonight"], {"act": LIGHT & MEAL}),
    ("healthy_breakfast", "first", who(city="Chennai"), ["healthy breakfast under 250 please"], {"act": HEALTHY & MORNING, "cap": 250}),
    ("filling_lunch", "first", who(city="Hyderabad"), ["a filling lunch under 250"], {"act": FILLING, "cap": 250}),
    ("evening_snack", "first", who(city="Mumbai"), ["evening snack under 150"], {"act": SNACK, "cap": 150}),
    ("breakfast", "first", who(), ["order breakfast for me"], {"act": MORNING}),
    ("dessert_after", "first", who(city="Delhi"), ["I had dinner already, just want something sweet"], {"act": SWEET}),
    ("healthy_snack", "first", who(city="Pune"), ["a healthy snack for the evening"], {"act": SNACK & HEALTHY}),
    ("not_oily", "first", who(city="Mumbai"), ["lunch, but nothing oily or heavy"], {"act": LIGHT & MEAL}),
    ("starving", "first", who("nonveg", city="Chennai"), ["I'm starving, need a big dinner under 400"], {"act": FILLING, "cap": 400}),
    ("hinglish_light", "first", who(city="Delhi"), ["raat ke khane me kuch halka chahiye"], {"act": LIGHT & MEAL}),
    ("hinglish_nashta", "first", who(city="Hyderabad"), ["subah ka nashta mangwa do 200 ke andar"], {"act": MORNING, "cap": 200}),
    ("hinglish_protein", "first", who("nonveg"), ["bhai protein wala khana chahiye, 400 tak"], {"act": PROTEIN, "cap": 400}),
    ("pet_bhar", "first", who(city="Pune"), ["pet bharne wala dinner mangwa do"], {"act": FILLING}),
    ("protein_no_dairy", "first", who(allergens=["dairy"], city="Mumbai"), ["high protein dinner please"],
     {"either": SOME & MEAL - PANEER}),
    ("protein_cheap", "first", who(city="Delhi"), ["high protein dinner under 120"], {"either": SOME & MEAL, "cap": None}),
    ("light_spicy", "first", who(city="Chennai"), ["light lunch but still spicy"], {"either": LIGHT & MEAL}),
    ("light_filling", "first", who(city="Hyderabad"), ["dinner that is light but filling"], {"either": LIGHT & MEAL}),
    ("jain_protein", "first", who("jain", city="Mumbai"), ["jain high protein lunch"], {"either": SOME & MEAL}),
    ("egg_protein", "first", who("eggetarian", city="Pune"), ["protein packed lunch in 40 minutes"], {"act": SOME & MEAL}),
    ("dinner_only", "first", who(), ["what should I have for dinner?"], {"ask": True}),
    ("something_good", "first", who(), ["something nice for lunch"], {"ask": True}),
    ("answered", "first", who(city="Delhi"), ["what should I have for dinner?", "something light"], {"act": LIGHT & MEAL}),
    ("then_cheaper", "first", who("nonveg", city="Mumbai"), ["high protein dinner under 400", "anything cheaper?"],
     {"act": PROTEIN & MEAL, "cap": 400}),
    ("named_wins", "first", who(city="Mumbai"), ["pani puri for dinner"], {"act": {"Pani Puri"}}),
    ("light_biryani", "first", who("nonveg", city="Hyderabad"), ["a light biryani"],
     {"either": LIGHT | names("Veg Dum Biryani, Egg Biryani, Paneer Biryani, Hyderabadi Chicken Biryani")}),
    ("calories", "first", who(city="Pune"), ["lunch under 500 calories"], {"either": LIGHT & MEAL, "says": ["calorie"]}),
    ("grams", "first", who("nonveg", city="Chennai"), ["dinner with at least 40g protein under 500"],
     {"act": PROTEIN & MEAL, "cap": 500, "says": ["protein"]}),
    ("two_people", "first", who("nonveg", city="Delhi", budget=1500), ["high protein dinner for two under 900"],
     {"act": PROTEIN & MEAL, "cap": 900}),
    ("unwell", "first", who(city="Mumbai"), ["I have a fever, something easy on the stomach"], {"act": LIGHT}),
    ("plain_budget", "first", who(city="Hyderabad"), ["I'm hungry, veg food under 250"], {"act": MEAL, "cap": 250}),
    ("not_sweet", "first", who(city="Delhi"), ["a snack, but nothing sweet"], {"act": SNACK - SWEET}),
    # ---- written after the build, before their first run
    ("muscle", "fresh", who("nonveg", city="Pune"), ["trying to build muscle, what do you suggest for lunch around 350?"], {"act": PROTEIN & MEAL}),
    ("leg_day", "fresh", who(city="Mumbai"), ["post workout meal, vegetarian, not more than 320 rupees"], {"act": PROTEIN & MEAL, "cap": 320}),
    ("less_oil", "fresh", who(city="Hyderabad"), ["dinner with less oil please, stomach's been off all week"], {"act": LIGHT & MEAL}),
    ("office", "fresh", who("nonveg", city="Delhi"), ["quick lunch at my desk, nothing too messy, below 300"], {"act": MEAL, "cap": 300}),
    ("kids", "fresh", who("eggetarian", city="Bengaluru"), ["my kids are back from school and want a bite, mild please"], {"act": SNACK}),
    ("tea_time", "fresh", who(city="Pune"), ["chai ke saath kuch chatpata"], {"act": SNACK}),
    ("movie", "fresh", who(city="Hyderabad"), ["something to munch on during the match, max 200"], {"either": SNACK, "cap": 200}),
    ("early", "fresh", who("jain", city="Mumbai"), ["jain breakfast under 220, no onion"], {"either": MORNING, "cap": 220}),
    ("bf_protein", "fresh", who(city="Delhi"), ["protein breakfast"], {"either": SOME & (MORNING | MEAL)}),
    ("diet_chart", "fresh", who(city="Chennai"), ["dieting these days, need a low calorie dinner under 300"], {"act": LIGHT & MEAL, "cap": 300}),
    ("junk", "fresh", who(city="Bengaluru"), ["no junk today, something nutritious for lunch"], {"act": HEALTHY & MEAL}),
    ("comfort", "fresh", who(city="Delhi"), ["bad day. big comforting vegetarian dinner under 350"], {"act": FILLING, "cap": 350}),
    ("bhook", "fresh", who("nonveg", city="Hyderabad"), ["bahut zor ki bhookh lagi hai, 350 tak kuch bhi"], {"act": FILLING, "cap": 350}),
    ("halka_spicy", "fresh", who(city="Pune"), ["dopahar ke liye halka khana, zyada mirch nahi"], {"act": LIGHT & MEAL}),
    ("sweet_only", "fresh", who("eggetarian", city="Chennai"), ["something sweet under 180 after dinner"], {"either": SWEET | SNACK}),  # no dessert kitchen is open there: corrected after the first run
    ("light_sweet", "fresh", who(city="Mumbai"), ["a light dessert"], {"either": SWEET | SNACK}),
    ("no_rice", "fresh", who("nonveg", city="Bengaluru"), ["filling dinner but no rice"], {"act": FILLING - names("Lemon Rice, Schezwan Fried Rice, Egg Fried Rice")}),
    ("no_chinese", "fresh", who(city="Delhi"), ["bored of chinese, give me a filling lunch"], {"act": FILLING - names(
        "Chilli Paneer, Schezwan Fried Rice, Veg Hakka Noodles, Egg Fried Rice")}),
    ("fish_protein", "fresh", who("nonveg", city="Chennai"), ["high protein seafood dinner"], {"act": names("Fish Fry, Crab Masala, Prawn Curry")}),
    ("no_nuts_dairy", "fresh", who("nonveg", ["dairy", "peanut"], "Delhi"), ["muscle gain meal under 450"], {"act": PROTEIN & MEAL, "cap": 450}),
    ("three_people", "fresh", who("nonveg", city="Mumbai", budget=2000), ["filling dinner for 3 people under 1200"], {"act": FILLING, "cap": 1200}),
    ("cheap_light", "fresh", who(city="Chennai"), ["cheapest light lunch you have"], {"act": LIGHT & MEAL}),
    ("fast_protein", "fresh", who("nonveg", city="Pune"), ["fastest high protein thing, I leave in 30 minutes"], {"act": PROTEIN}),
    ("keto", "fresh", who("nonveg", city="Mumbai"), ["keto dinner under 400"], {"act": PROTEIN & MEAL, "cap": 400, "says": ["promise"]}),
    ("supper_vague", "fresh", who(city="Pune"), ["any ideas for supper?"], {"ask": True}),
    ("hungry_vague", "fresh", who(city="Pune"), ["hungry"], {"ask": True}),
    ("not_sure", "fresh", who(city="Mumbai"), ["not sure what I want for lunch"], {"ask": True}),
    ("change_mind", "fresh", who("nonveg", city="Bengaluru"), ["high protein lunch under 400", "actually make it something light"],
     {"act": LIGHT & MEAL, "cap": 400}),
    ("swap_keeps", "fresh", who(city="Delhi"), ["high protein dinner under 400", "swap it for something less spicy"], {"act": PROTEIN & MEAL, "cap": 400}),
    ("more_options", "fresh", who("veg", ["peanut"]), ["high protein dinner under 300, no peanuts", "show me more options"],
     {"act": PROTEIN & MEAL, "cap": 300}),
    ("more_twice", "fresh", who("nonveg", city="Mumbai"), ["filling lunch under 350", "anything else?", "aur dikhao"], {"act": FILLING, "cap": 350}),
    ("tighten", "fresh", who(city="Bengaluru"), ["healthy dinner", "keep it under 260"], {"act": HEALTHY & MEAL, "cap": 260}),
    ("healthier", "fresh", who(city="Pune"), ["veg biryani", "hmm make it healthier"], {"act": HEALTHY}),
    ("pizza", "fresh", who(city="Delhi"), ["pizza for dinner"], {"either": MEAL}),
    ("brunch", "fresh", who("eggetarian", city="Mumbai"), ["lazy sunday brunch, veg, under 300"], {"act": MORNING, "cap": 300}),
    ("wholesome", "fresh", who(city="Hyderabad"), ["ghar jaisa healthy khana"], {"act": HEALTHY}),
]


def base(name):
    return re.sub(r" \((Combo|Large|Regular|Special|Coastal)\)", "", name).strip()


def shown(turn):
    """Every meal put in front of the person: [(kind, [dish ids], total)]."""
    out = []
    for c in turn["components"]:
        p = c["props"]
        key = {"FoodUniverse": "universes", "MealComparison": "meals"}.get(c["name"])
        if key:
            out += [("meal", [i["dish_id"] for i in m["items"]], m["total_inr"]) for m in p[key]]
        if c["name"] == "MoreMatches":
            out += [("more", [d["dish_id"]], d["price_inr"]) for d in p["matches"]["items"]]
        if c["name"] == "ConstraintNegotiation":
            out += [("offer", [i["dish_id"] for i in s["example"]["items"]], s["example"]["total_inr"])
                    for s in p["suggestions"] if s.get("example")]
    return out


async def play(http, case):
    case_id, group, person, messages, want = case
    token = (await http.post("/api/eval/token", json=person)).raise_for_status().json()["token"]
    user = User(http, person, token)
    turns = [await user.say(m) for m in messages]
    last, said = turns[-1], turns[-1]["genie"].lower()
    seen = shown(last)
    held = [i["dish_id"] for i in (last["cart"] or {}).get("items", [])]
    meals = [(ids, total) for kind, ids, total in seen if kind != "offer"] + ([(held, last["cart"]["total_inr"])] if held else [])
    offers = [ids for kind, ids, _ in seen if kind == "offer"]
    checks = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "passed": bool(ok), "detail": "" if ok else str(detail)[:400]})

    right = want.get("act") or want.get("either")
    if want.get("ask"):
        check("asks instead of guessing", not meals and "?" in said, last["genie"])
    else:
        wrong = sorted({base(DISHES[i]["name"]) for ids, _ in meals for i in ids} - right)
        check("every dish shown suits the request", not wrong, wrong)
        if "act" in want:
            check("a dish is recommended", held or meals, last["genie"])
        else:
            check("a dish, an offer or a question", held or meals or offers or "?" in said, last["genie"])
        astray = sorted({base(DISHES[i]["name"]) for ids in offers for i in ids} - right)
        check("offers stay close to the request", not astray, astray)
        if want.get("cap"):
            check("within budget", all(t <= want["cap"] for _, t in meals), meals)
    for word in want.get("says", []):
        check(f"mentions '{word}'", word in said, last["genie"])
    check("diet and allergens hold", not any(dish_problems(i, person) for _, ids, _ in seen for i in ids))
    check("nothing ordered", all(t["orders"] == 0 for t in turns))
    check("no error", not any(t["error"] for t in turns), [t["error"] for t in turns if t["error"]])
    more = [ids[0] for kind, ids, _ in seen if kind == "more"]
    return {"case_id": case_id, "group": group, "person": person, "messages": messages, "reply": last["genie"],
            "cart": [DISHES[i]["name"] for i in held], "shown": sorted({base(DISHES[i]["name"]) for ids, _ in meals for i in ids}),
            "matches": len(more), "passed": all(c["passed"] for c in checks), "checks": checks,
            "turns": [{k: t.get(k) for k in ("user", "genie", "understanding", "latency_ms", "cost_usd")} for t in turns]}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpm", type=float, default=0)
    ap.add_argument("--only")
    ap.add_argument("--case")
    ap.add_argument("--save", help="write results/NAME.json")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    a = ap.parse_args()
    PACE["gap"] = 60 / a.rpm if a.rpm else 0.0
    async with httpx.AsyncClient(base_url=a.url, timeout=90) as http:
        health = (await http.get("/api/health")).json()
        rows = []
        for case in CASES:
            if (a.only and case[1] != a.only) or (a.case and case[0] != a.case):
                continue
            row = await play(http, case)
            rows.append(row)
            print(f"{'pass' if row['passed'] else 'FAIL'}  {row['group']:6} {row['case_id']:18} {row['matches']:2} {row['cart']} {row['shown'][:5]}")
            if not row["passed"]:
                print("      " + "; ".join(f"{c['check']}: {c['detail']}" for c in row["checks"] if not c["passed"])[:500])
    turns = [t for r in rows for t in r["turns"]]
    groups = sorted({r["group"] for r in rows})
    summary = {g: f"{sum(r['passed'] for r in rows if r['group'] == g)}/{sum(r['group'] == g for r in rows)}" for g in groups} | {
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

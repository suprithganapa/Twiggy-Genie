"""Genie's state machine (LangGraph).

    understand -> clarify | recommend | edit | several | checkout | place | track | cancel | usual | inform

The model, when there is one, only helps `understand`. Every later node is ordinary code acting on tool results, so
Genie cannot claim something a tool did not return. `place` is reachable from an explicit approval and nowhere else.

Ask or act? Genie acts when the request has at least one usable constraint, because a draft costs nothing until it is
approved. It asks when there is nothing to act on, when a word points at more than one thing, or when acting would
throw away work the user did by hand. A message with several instructions goes to `several` (see plan.py): all of them
are matched to the cart first, a question comes before any change, and whatever is not done is named in the reply.
"""

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from .. import suitability
from ..accounts import UserContext
from ..allergens import DATASET_ALLERGENS
from ..catalog import base_name, matches, stem, words
from ..config import settings
from ..errors import DomainError
from . import llm
from .nlu import DISH_WORDS, VOICE_CONFIRM, Turn, Wanted, combine, is_unsure, parse, tidy
from .plan import COMMANDS, MOST, ORDERS, answer, fold, leading, read, resolve, split
from .tools import MAX_CALLS_SEVERAL, Toolbox

log = logging.getLogger("twiggy.agent")

COMPONENTS = {"DishCard", "RestaurantCard", "MealComparison", "FoodUniverse", "ConstraintNegotiation", "CartPreview",
              "TrustPassport", "ConfirmationPanel", "OrderTimeline", "QuickReplies", "MoreMatches"}
LEAVE_OUT = re.compile(r"(?:but |and )?(?:no|not|without) (?:the |any )?([a-z]+(?: [a-z]+){0,2}?)(?:,? (?:please|thanks|thank you))?[.!]*")
PAGE = 9          # dishes in the first page of "more matches"
WISHES = ("occasion", "goals", "goal_level", "exclude_cuisines")     # what the food is for and should be like


@dataclass
class Deps:
    """Per-turn services. Never stored in state."""
    user: UserContext
    tool: Toolbox
    emit: Callable[[str, dict[str, Any]], None]
    usual: Callable[[], Any]
    source: str = "text"        # text | voice | button
    action: dict[str, Any] | None = None
    stats: dict[str, Any] = field(default_factory=lambda: {"understanding": "grammar", "input_tokens": 0,
                                                           "output_tokens": 0, "cost_usd": 0.0, "injection": False})
    said: list[str] = field(default_factory=list)
    seen: list[str] = field(default_factory=list)   # dishes on the user's screen, so "more options" brings new ones
    hold: bool = False          # more instructions follow, so no preview yet
    model_calls: int = 0

    def say(self, text: str) -> None:
        self.said.append(text)
        self.emit("text", {"text": text})

    def show(self, name: str, **props: Any) -> None:
        if name not in COMPONENTS:
            raise ValueError(name)
        self.emit("component", {"name": name, "props": props})

    def trace(self, step: str, detail: str, **data: Any) -> None:
        self.emit("trace", {"step": step, "detail": detail, "data": data})


class Genie(TypedDict, total=False):
    text: str
    turn: dict[str, Any]
    plan: dict[str, Any] | None  # several instructions: {"turns", "unknown", "clash", "answers"}
    # Memory of the conversation, persisted between turns.
    limits: dict[str, Any]       # hard: max_total, max_eta_minutes, exclude_allergens, diet
    craving: dict[str, Any]      # what is being looked for
    options: list[dict[str, Any]]      # meals last shown, in order
    suggestions: list[dict[str, Any]]  # counterfactuals waiting for a yes
    pending: dict[str, Any] | None     # {"kind": "approval" | "suggestion" | "replace" | "which"}
    drafted: list[str]           # dish ids Genie put in the cart, so hand-picked items are never discarded silently
    order_id: str | None
    shown: list[str]             # dish ids already offered for this craving
    inherited: bool              # limits came from the cart, not from this conversation (first turn only)


PERSISTED = ("limits", "craving", "options", "suggestions", "pending", "drafted", "order_id", "shown")
R = Runtime[Deps]


def rupees(n: int) -> str:
    return f"₹{n:,}"


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def names(meal: dict[str, Any]) -> str:
    parts = [f"{i['quantity']} × {i['name']}" if i["quantity"] > 1 else i["name"] for i in meal["items"]]
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


# ---- understand -----------------------------------------------------------------------------

async def understand(s: Genie, runtime: R) -> Genie:
    d, started = runtime.context, time.perf_counter()
    if d.action:
        d.trace("Understand", f"Button: {d.action['type']}")
        return {"turn": Turn().model_dump()}
    waiting = s.get("pending") or {}
    if waiting.get("kind") == "which":
        if meant := answer(s["text"], waiting["among"]):
            plan = waiting["plan"] | {"answers": {**waiting["plan"].get("answers", {}), str(waiting["at"]): meant}}
            d.stats["intent"] = "several"
            d.trace("Understand", "That answers which dish was meant")
            return {"turn": Turn().model_dump(), "plan": plan}
        s["pending"] = None
        if parse(s["text"]).intent != "deny":
            d.say("I have set aside “" + "”, “".join(t["said"] for t in waiting["plan"]["turns"] if t["said"]) + "”.")
    parts, settle = read(s["text"]), None
    if (m := LEAVE_OUT.fullmatch(s["text"].strip().lower())) and all(w in DISH_WORDS for w in words(m[1])):
        # "No vada", with a vada in the cart, is about that vada. Without one it is a taste, and stays one.
        if any(matches(m[1], i["name"]) for i in (await d.tool("view_cart"))["items"]):
            parts = read(f"remove the {m[1]}")
    if waiting.get("kind") in ("replace", "suggestion") and parts[0][1].intent not in ("override", "confirm", "deny"):
        # "Yes, and make it two": the open question is settled first, then the rest applies to the cart that leaves.
        first, rest = leading(s["text"])
        settle = "confirm" if parse(first).intent == "confirm" or REPLACE_YES.fullmatch(first) else \
            "deny" if parse(first).intent == "deny" or REPLACE_NO.fullmatch(first) else None
        whole = re.sub(r"[^\w ]", "", s["text"].lower()).strip()
        only_answer = REPLACE_YES.fullmatch(whole) or REPLACE_NO.fullmatch(whole)
        after = read(rest) if settle and rest and not only_answer else []
        if any(t.has_request or t.spice_shift or t.intent in COMMANDS - {"checkout"} for _, t in after) and (settle == "confirm" or any(t.intent in COMMANDS for _, t in after)):
            parts = after
        else:
            settle = None
    if len(parts) == 1:
        turn = await with_model(d, s, *parts[0])
        extra = [parse(a).model_copy(update={"said": a}) for a in turn.also if tidy(a) in tidy(s["text"])
                 and tidy(a) != tidy(s["text"]).strip(" .!?")]
        turns = [turn, *(t for t in extra if t.intent in COMMANDS or t.unexplained)] if turn.intent in COMMANDS else [turn]
    else:
        turns = []
        for n, (said, t) in enumerate(parts):    # the model reads at most two of them, and only the doubtful ones
            asked = n < MOST and d.model_calls < 2
            turns.append((await with_model(d, s, said, t) if asked else t).model_copy(update={"said": said}))
    if len(turns) > 1 or settle:
        reading = fold([t.model_copy(update={"said": t.said or s["text"]}) for t in turns] if settle else turns)
        if not settle and len(reading.turns) == 1 and not reading.unknown and not reading.clash:
            turn = reading.turns[0]
        elif reading.turns or reading.unknown or settle:
            d.stats["intent"] = "several"
            limits: dict[str, Any] = {}
            for t in reading.turns:
                limits = merge_limits({"limits": limits}, t, d.user.budget_inr)
            d.trace("Understand", f"{len(turns)} instructions", reader=d.stats["understanding"], constraints=limits,
                    instructions=[t.said for t in turns], ms=round((time.perf_counter() - started) * 1000, 1))
            return {"turn": Turn().model_dump(), "plan": reading.model_dump() | {"answers": {}, "settle": settle},
                    "pending": s.get("pending")}
        else:
            turn = Turn(intent="checkout")
    if turn.intent == "confirm" and d.source == "voice" and not VOICE_CONFIRM.fullmatch(
            re.sub(r"[.!?]", "", s["text"].lower()).strip()) and (s.get("pending") or {}).get("kind") == "approval":
        turn = Turn(intent="unknown", notes=["voice_approval"])
    if (s.get("pending") or {}).get("kind") == "replace":
        # An answer to "Replace it with ...?". Read this way only while that question is open: said to an approval,
        # "replace it" is a change and must never count as a yes.
        said = re.sub(r"[^\w ]", "", s["text"].lower()).strip()
        if REPLACE_YES.fullmatch(said):
            turn = Turn(intent="confirm")
        elif REPLACE_NO.fullmatch(said):
            turn = Turn(intent="deny")
    d.stats["intent"] = turn.intent
    d.trace("Understand", turn.intent.replace("_", " "), reader=d.stats["understanding"],
            constraints={k: v for k, v in turn.model_dump(exclude_defaults=True).items() if k != "intent"},
            ms=round((time.perf_counter() - started) * 1000, 1))
    return {"turn": turn.model_dump(), "pending": s.get("pending")}


async def with_model(d: Deps, s: Genie, text: str, turn: Turn) -> Turn:
    """The grammar's reading, with the model's help when the mode calls for it."""
    if not settings.llm_enabled or turn.intent in ("confirm", "deny", "override") or \
            settings.llm_mode != "always" and not is_unsure(text, turn):
        return turn
    situation = f"cart lines: {len(s.get('drafted') or [])}; waiting for: {(s.get('pending') or {}).get('kind')}"
    d.model_calls += 1
    try:
        reading, usage = await llm.understand(text, situation)
    except llm.LLMUnavailable:
        if d.stats["understanding"] != "llm":
            d.stats["understanding"] = "grammar_fallback"
        d.trace("Model", "Model unavailable, continuing with the built-in grammar")
        return turn
    d.stats |= {"understanding": "llm", "input_tokens": d.stats.get("input_tokens", 0) + usage.input_tokens,
                "output_tokens": d.stats.get("output_tokens", 0) + usage.output_tokens,
                "cost_usd": d.stats.get("cost_usd", 0.0) + usage.cost_usd}
    return combine(turn, reading)


ABOUT_CART = re.compile(r"\b(?:it|this|that|these|those|them|my (?:cart|order)|the (?:cart|order|total|dish)|isko|ise)\b")
REPLACE_YES = re.compile(r"(yes|yeah|yep|ok|okay|sure|haan|ha)? ?(please )?(replace|swap|switch|change)( it| that| them)?( please)?")
REPLACE_NO = re.compile(r"(no|nope|nahi)? ?(keep|leave) (it|that|mine|my cart|the cart|my order|what i have)( please)?")

Route = Literal["clarify", "recommend", "edit", "checkout", "place", "track", "cancel", "usual", "inform", "accept",
                "several", "more"]


def route(s: Genie, runtime: R) -> Route:
    d, turn, pending = runtime.context, Turn(**s["turn"]), s.get("pending") or {}
    if d.action:
        return {"approve": "place", "accept": "accept", "choose": "edit", "add": "edit", "checkout": "checkout",
                "track": "track", "cancel": "cancel"}[d.action["type"]]
    if s.get("plan"):
        return "several"
    match turn.intent:
        case "confirm":
            return {"approval": "place", "suggestion": "accept", "replace": "accept"}.get(pending.get("kind", ""),
                                                                                         "checkout")
        case "deny" | "override" | "help" | "show_cart" | "clear_cart" | "keep":
            return "inform"
        case "track":
            return "track"
        case "cancel_order":
            return "cancel"
        case "usual":
            return "usual"
        case "checkout":
            return "checkout"
        case "more":
            return "more"
        case "set_quantity" | "swap" | "remove" | "add" | "pick" | "change_restaurant":
            return "edit"
    if turn.notes == ["voice_approval"] or turn.notes and turn.notes[0].startswith("did_you_mean_"):
        return "inform"
    if turn.has_request or (turn.people or turn.quantity or turn.spice_shift or turn.occasion) and s.get("craving"):
        return "recommend"
    return "clarify"


# ---- shared steps ---------------------------------------------------------------------------

def merge_limits(s: Genie, turn: Turn, usual_budget: int | None = None) -> dict[str, Any]:
    """Limits accumulate over the conversation. Exclusions only ever grow; the rest change when restated."""
    limits = dict(s.get("limits") or {})
    for key in ("max_total", "max_eta_minutes", "diet"):
        if getattr(turn, key) is not None:
            limits[key] = getattr(turn, key)
    if turn.own_budget and turn.max_total is None and (cap := limits.get("max_total") or usual_budget):
        limits["max_total"] = cap
    if turn.exclude_allergens:
        limits["exclude_allergens"] = sorted({*limits.get("exclude_allergens", []), *turn.exclude_allergens})
    return limits


async def apply_limits(d: Deps, limits: dict[str, Any]) -> dict[str, Any]:
    return await d.tool("set_order_limits", **limits)


async def offer_approval(d: Deps, s: Genie, lead: str = "") -> Genie:
    """Preview the cart and wait. Nothing is ordered here."""
    if d.hold:
        return {}
    try:
        p = await d.tool("preview_order")
    except DomainError as e:
        return await explain_block(d, s, e)
    extra = p["additional_confirmation_reasons"]
    if lead:
        d.say(lead)
    line = f"{rupees(p['total_inr'])} from {p['restaurant_name']}, about {p['eta_minutes']} minutes."
    if extra:
        line += " " + " ".join(r["message"] for r in extra) + " I will ask you twice."
    d.say(line + (" Shall I place the order?" if d.source != "voice" else " Say \"confirm order\" or tap approve."))
    d.show("ConfirmationPanel", stage=1, total_inr=p["total_inr"], eta_minutes=p["eta_minutes"], items=p["items"],
           restaurant_name=p["restaurant_name"], expires_at=p["expires_at"], reasons=extra,
           delivery_address=p["delivery_address"], warnings=p["warnings"], passport=p["trust_passport"])
    d.trace("Validate", "All policy checks passed", checks=[{k: c[k] for k in ("label", "status", "code")}
                                                          for c in p["trust_passport"]["checks"]])
    return {"pending": {"kind": "approval", "confirmation_id": p["confirmation_id"],
                        "passport_hash": p["trust_passport"]["passport_hash"]}, "suggestions": []}


async def explain_block(d: Deps, s: Genie, e: DomainError) -> Genie:
    if e.code == "OVER_ORDER_LIMIT":
        cart = await d.tool("view_cart")
        total, cap = cart["total_inr"], cart["limits"].get("max_total", 0)
        fix = {"label": f"Raise the limit to {rupees(total)}", "relaxes": ["budget"], "changes": {"max_total": total},
               "keep_cart": True}
        d.say(f"The cart comes to {rupees(total)}, which is {rupees(total - cap)} over your {rupees(cap)} limit. "
              "Raise the limit, or tell me what to change?")
        d.show("ConstraintNegotiation", suggestions=[fix], protected=[])
        return {"pending": {"kind": "suggestion"}, "suggestions": [fix]}
    d.say(e.message)
    return {"pending": None}


def craving_args(c: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in c.items() if k not in ("prefer", "restaurant_name")}


def no_sweets(c: dict[str, Any]) -> dict[str, Any]:
    """Nobody who asks for "something under 200" means a dessert. One has to be asked for."""
    named = [c.get("query") or "", *(w["query"] for w in c.get("dishes") or [])]
    if c.get("cuisine") or c.get("restaurant_id") or any(w in DISH_WORDS for q in named for w in words(q)):
        return c
    return c | {"exclude_cuisines": sorted({*(c.get("exclude_cuisines") or []), "Desserts"})}


async def optimize(d: Deps, s: Genie, craving: dict[str, Any], limits: dict[str, Any], **extra: Any) -> dict[str, Any]:
    args = craving_args(no_sweets(craving)) | extra
    cap = limits.get("max_total")
    # The profile budget describes a usual meal. It guides single meals; for "10 biryanis" the second approval applies.
    if cap is None and craving.get("portions", 1) == 1 and craving.get("dish_count", 1) == 1 \
            and not craving.get("dishes"):
        cap = d.user.budget_inr
    out = await d.tool("optimize_meal", **(args | {"max_total": extra.get("max_total", cap),
                                                   "max_eta_minutes": limits.get("max_eta_minutes")}))
    d.trace("Optimize", f"{out['valid']} valid of {out['considered']}", rejected=out["rejected"],
            weights=("relevance .40, then .60 of: " if craving.get("goals") or craving.get("occasion") else "")
            + "rating .30, price .20, speed .18, restaurant .12, spice .12, history .08",
            top=[{"name": names(m), "score": m["score"], "breakdown": m["score_breakdown"]}
                 for m in out["recommendations"][:3]])
    return out


def pick_universe(out: dict[str, Any], prefer: str | None) -> dict[str, Any]:
    want = prefer or "EQUILIBRIUM"
    return next(u for u in out["universes"] if want in u["universes"])


async def fill_cart(d: Deps, meal: dict[str, Any]) -> None:
    for n, item in enumerate(meal["items"]):
        await d.tool("add_to_cart", dish_id=item["dish_id"], quantity=item["quantity"], replace_cart=n == 0 or None)


def meal_reason(meal: dict[str, Any], craving: dict[str, Any] | None = None) -> str:
    items, why = meal["items"], suitability.why(meal, (craving or {}).get("goals") or [])
    if len(items) == 1:
        i = items[0]
        return f"{names(meal)}: rated {i['rating']}, spice {i['spice_level']} of 5." + (f" {why}" if why else "")
    return f"{names(meal)}, all from one kitchen." + (f" {why}" if why else "")


def show_more(d: Deps, craving: dict[str, Any], limits: dict[str, Any], out: dict[str, Any], before: list[str]) -> list[str]:
    """The grid of further matches, with what the browser needs to fetch the next page itself. Nothing in it is ordered
    or put in the cart until the user does so. Returns the dish ids now on screen."""
    best = [i["dish_id"] for u in out["universes"] for i in u["items"]] if out["universes"] else []
    hidden = list(dict.fromkeys([*before, *best]))[-100:]
    items = out["more"]["items"]
    if items and not d.hold:
        search = {k: v for k, v in no_sweets(craving_args(craving)).items() if v and k not in ("dish_count", "dishes")}
        cap = limits.get("max_total") or (d.user.budget_inr if craving.get("portions", 1) == 1 else None)
        search |= {k: v for k, v in (("max_total", cap), ("max_eta_minutes", limits.get("max_eta_minutes"))) if v}
        d.show("MoreMatches", matches=out["more"], search=search | {"exclude_dish_ids": hidden},
               goals=craving.get("goals") or [])
    return [*hidden, *(i["dish_id"] for i in items)][-100:]


def as_meal(dish: dict[str, Any], portions: int = 1) -> dict[str, Any]:
    return {"items": [dish | {"quantity": portions}], "restaurant_id": dish["restaurant_id"],
            "restaurant_name": dish["restaurant_name"], "cuisine": dish["cuisine"], "eta_minutes": dish["eta_minutes"],
            "total_inr": dish["price_inr"] * portions, "rating": dish["rating"]}


async def draft(d: Deps, s: Genie, meal: dict[str, Any], lead: str) -> Genie:
    await fill_cart(d, meal)
    return {"drafted": [i["dish_id"] for i in meal["items"]]} | await offer_approval(d, s, lead)


# ---- nodes ----------------------------------------------------------------------------------

async def clarify(s: Genie, runtime: R) -> Genie:
    d, turn = runtime.context, Turn(**s["turn"])
    if turn.occasion:
        d.trace("Decide", "Ask: nearly every dish here could be " + turn.occasion)
        d.say("Happy to. " + ("What kind of meal" if turn.occasion == "meal" else f"What should {turn.occasion} be like")
              + ": light, filling, high in protein, or spicy? You can also name a dish or a budget.")
        d.show("QuickReplies", options=["Something light", "Something filling", "High in protein", "Something spicy"])
        kept: dict[str, Any] = {"occasion": turn.occasion}
        if turn.people:
            kept |= {"dish_count": min(4, max(2, turn.people)), "portions": max(1, round(turn.people / min(4, max(2, turn.people))))}
        return {"pending": None, "craving": kept, "options": [], "shown": []}
    d.trace("Decide", "Ask: the message has nothing to search on")
    d.say("Happy to. Give me one thing to go on: a dish or cuisine, how spicy, or a budget?")
    d.show("QuickReplies", options=["Something spicy", "Under ₹200", "Something quick", "Surprise me"])
    return {"pending": None}


async def recommend(s: Genie, runtime: R) -> Genie:
    d, turn = runtime.context, Turn(**s["turn"])
    old, before = dict(s.get("craving") or {}), dict(s.get("limits") or {})
    new_subject = bool(turn.query or turn.cuisine or turn.restaurant or turn.dishes or turn.delegated or turn.feast
                       or turn.occasion and old and turn.occasion != old.get("occasion"))
    if not new_subject and turn.goals and turn.intent != "browse" and (
            not s.get("drafted") or not ABOUT_CART.search(s["text"].lower())):
        old = {k: v for k, v in old.items() if k not in ("query", "dishes")}   # "something light" is no longer that dosa
    if s.get("inherited") and new_subject:  # a fresh craving gets a fresh budget and deadline, never fewer exclusions
        s["limits"] = {k: v for k, v in s["limits"].items() if k in ("exclude_allergens", "diet")}
    limits = merge_limits(s, turn, d.user.budget_inr)
    if turn.own_budget and "max_total" not in limits:
        d.say(NO_BUDGET)
    # A new dish or cuisine replaces the old one. Budget, time and exclusions carry over (they are in `limits`).
    craving = {} if new_subject else dict(old)
    if turn.query:
        craving["query"] = turn.query
    if turn.cuisine:
        craving["cuisine"] = turn.cuisine
    if turn.dishes:
        craving["dishes"] = [w.model_dump() for w in turn.dishes]
    if turn.exclude_words:
        craving["exclude_words"] = turn.exclude_words
    if turn.occasion:
        craving["occasion"] = turn.occasion
    if turn.goals:
        also = re.search(r"\b(?:also|too|as well|bhi)\b", s["text"].lower())
        craving["goals"] = list(dict.fromkeys([*(craving.get("goals") or []), *turn.goals])) if also else turn.goals
        craving.pop("goal_level", None)
    unwanted = {*(craving.get("exclude_cuisines") or []), *turn.exclude_cuisines} - {turn.cuisine}
    craving.pop("exclude_cuisines", None)
    if unwanted:
        craving["exclude_cuisines"] = sorted(unwanted)
        if craving.get("cuisine") in unwanted:
            craving.pop("cuisine")
    if turn.spice_shift and old and s.get("options"):
        level = max(i["spice_level"] for i in s["options"][0]["items"])
        craving.pop("min_spice", None)
        craving.pop("max_spice", None)
        craving |= {"max_spice": max(0, level - 1)} if turn.spice_shift == "less" else {"min_spice": min(5, level + 1)}
    elif turn.min_spice is not None or turn.max_spice is not None:
        craving.pop("min_spice", None)
        craving.pop("max_spice", None)
        craving |= {k: v for k in ("min_spice", "max_spice") if (v := getattr(turn, k)) is not None}
    if turn.prefer:
        craving["prefer"] = turn.prefer
    count = turn.quantity or turn.people
    if count and count > settings.max_quantity_per_item:
        d.say(f"One order can hold up to {settings.max_quantity_per_item} portions of a dish.")
        return {}
    if turn.feast or (turn.people and not (turn.query or turn.dishes or craving.get("query"))):
        craving["dish_count"] = min(4, max(2, turn.people or 3))
        craving["portions"] = max(1, round((turn.people or 3) / craving["dish_count"]))
    elif count and not turn.dishes:
        craving["portions"] = count
    for note in turn.notes:
        d.say(note)
    unverifiable = sorted(set(turn.exclude_allergens) - set(DATASET_ALLERGENS))
    if unverifiable:
        d.say(f"The menus do not label {', '.join(unverifiable)}, so I can skip dishes named after it but cannot "
              "verify the rest.")
    if turn.unavailable and not new_subject:
        return unavailable(d, turn)

    cart = await apply_limits(d, limits)
    if turn.restaurant:
        found = await find_restaurant(d, turn.restaurant)
        if not found["exact"]:
            return {"limits": limits, "craving": craving} | await suggest_restaurant(d, s, turn, craving, limits, found)
        craving |= {"restaurant_id": found["exact"]["restaurant_id"], "restaurant_name": found["exact"]["name"]}

    refining = not new_subject and bool(cart["items"])
    by_genie = all(i["dish_id"] in (s.get("drafted") or []) for i in cart["items"])
    # Searching again is right only while the cart is exactly what the last search drafted. Once it holds anything else,
    # a new search would throw that away.
    redraft = bool(old and s.get("options")) and {i["dish_id"] for i in cart["items"]} == \
        {i["dish_id"] for i in s["options"][0]["items"]}
    taste = turn.min_spice is not None or turn.max_spice is not None or bool(turn.prefer or turn.goals)
    # "Make it mild" is about the cart. "Spicy veg under 200" describes something new.
    if refining and not redraft and (turn.spice_shift or taste and turn.intent == "refine" and ABOUT_CART.search(
            s["text"].lower())):
        return await carry_out(s, runtime, [turn.model_copy(update={"intent": "swap"})])
    if refining and not redraft and not taste and turn.intent == "refine" and (by_genie or not cart["problems"]):
        if not cart["problems"]:
            d.say("Noted.")  # a cart that was put together piece by piece and already satisfies the new limit
        return {"limits": limits} | await offer_approval(d, s)

    page = 0 if craving.get("dishes") else PAGE
    out = await optimize(d, s, craving, limits, more=page)
    while not out["feasible"] and craving.get("dish_count", 1) > 1 and any(craving.get(k) for k in WISHES):
        people = craving["dish_count"] * craving["portions"]      # fewer kinds that suit, rather than kinds that do not
        craving |= {"dish_count": craving["dish_count"] - 1, "portions": -(-people // (craving["dish_count"] - 1))}
        out = await optimize(d, s, craving, limits, more=page)
    if not out["feasible"] and not out["subject_total"] and craving.get("query") and (
            craving.get("goals") or craving.get("occasion") in ("breakfast", "snack")) and not any(
            w in DISH_WORDS for w in words(craving["query"])):
        # "healthy pizza": the word means nothing to these menus, but the rest of the request does. Say so and use it.
        d.say(f"No menu here lists “{craving.pop('query')}”, so I went by the rest.")
        out = await optimize(d, s, craving, limits, more=page)
    base: Genie = {"limits": limits, "craving": craving, "shown": []}
    if not out["feasible"]:
        return base | negotiate(d, turn, craving, limits, out)

    meal = pick_universe(out, craving.get("prefer"))
    options = [meal, *(u for u in out["universes"] if u is not meal)]
    for n, u in enumerate(options):
        u["option"] = n  # what a tap on it, or "the second one", refers to
    if len(out["universes"]) > 1 and not d.hold:
        d.show("FoodUniverse", universes=out["universes"], chosen=meal["universes"][0], valid=out["valid"],
               considered=out["considered"], typical=out["typical"])
    if turn.intent == "browse":
        why = suitability.why(meal, craving.get("goals") or [])
        d.say(f"{plural(out['valid'], 'dish') if out['valid'] == 1 else str(out['valid']) + ' dishes'} fit. "
              "Here are the strongest." + (f" {suitability.CAVEAT.replace('That is my estimate', 'What suits you is my estimate')}" if why else ""))
        if len(out["universes"]) == 1 and not d.hold:
            d.show("MealComparison", meals=[meal])
        base["shown"] = show_more(d, craving, limits, out, [])
        return base | {"options": options, "pending": None}
    hand_picked = [i for i in cart["items"] if i["dish_id"] not in (s.get("drafted") or [])]
    if hand_picked:
        d.say(f"Your cart already has {hand_picked[0]['name']} from {cart['restaurant_name']}. Replace it with "
              f"{names(meal)} for {rupees(meal['total_inr'])}?")
        d.show("QuickReplies", options=["Yes, replace it", "Keep my cart"])
        base["shown"] = show_more(d, craving, limits, out, [])
        return base | {"options": options, "pending": {"kind": "replace", "limits": before}}
    d.trace("Decide", "Act: enough to go on, and a draft is free to change")
    why = {"VELOCITY": "The fastest that fits. ", "VALUE": "The cheapest that fits. ",
           "INDULGENCE": "The top rated that fits. "}.get(craving.get("prefer", ""), "")
    done = base | {"options": options} | await draft(d, s, meal, why + meal_reason(meal, craving))
    done["shown"] = show_more(d, craving, limits, out, [])
    return done


async def more(s: Genie, runtime: R) -> Genie:
    """ "Show me more options": the same request with every limit kept, minus what is already on screen."""
    d = runtime.context
    craving, limits = dict(s.get("craving") or {}), dict(s.get("limits") or {})
    if not craving and not limits:
        return await clarify(s, runtime)
    single = {k: v for k, v in craving.items() if k not in ("dishes", "dish_count")}
    seen = list(dict.fromkeys([*(s.get("shown") or []), *(i for i in d.seen if re.fullmatch(r"[A-Z]\d{1,6}", i))]))[-100:]
    out = await optimize(d, s, single, limits, exclude_dish_ids=seen, more=PAGE, more_only=True)
    if not out["more"]["items"]:
        d.say("That is everything that fits. " + ("I could look further if you relax one thing:" if out["negotiation"] else
                                                 "Tell me what to change and I will look again."))
        if out["negotiation"]:
            d.show("ConstraintNegotiation", suggestions=out["negotiation"], protected=[])
            return {"pending": {"kind": "suggestion"}, "suggestions": out["negotiation"]}
        return {}
    kept = [suitability.describe(craving.get("occasion"), craving.get("goals") or []) or craving.get("query") or craving.get("cuisine")]
    kept += [f"under {rupees(limits['max_total'])}"] if limits.get("max_total") else []
    kept += [f"within {limits['max_eta_minutes']} minutes"] if limits.get("max_eta_minutes") else []
    kept += [f"no {a.replace('_', ' ')}" for a in sorted({*d.user.allergens, *limits.get("exclude_allergens", [])})]
    d.say(f"{plural(len(out['more']['items']), 'more match').replace('matchs', 'matches')}, same rules as before"
          + (f": {', '.join(k for k in kept if k)}." if any(kept) else ".") + " Your cart has not changed.")
    now = show_more(d, single, limits, out | {"universes": []}, seen)
    return {"shown": now, "options": [as_meal(i, craving.get("portions", 1)) for i in out["more"]["items"]]}


def unavailable(d: Deps, turn: Turn) -> Genie:
    d.say(f"No menu here lists {turn.unavailable[0].rstrip('s')} items, only food. I can add another dish instead.")
    return {}


def why_blocked(out: dict[str, Any], user: UserContext) -> str:
    """Name the rule that explains the result, not whichever one happened to be hit first."""
    total, reasons = out["subject_total"], out["subject_reasons"]
    label = {k: f"break your {user.diet if user.diet != 'veg' else 'vegetarian'} diet" if k == "diet" else
             f"contain {k.replace('_', ' ')}" for k in reasons}
    whole = [k for k, n in reasons.items() if n == total]
    if total == 1:
        return out["blocked_examples"][0]
    if whole:
        best = next((k for k in whole if k != "diet"), whole[0])
        return f"All {total} matching dishes {label[best]}."
    return f"Of {total} matching dishes, " + " and ".join(f"{n} {label[k]}" for k, n in reasons.items()) + "."


def negotiate(d: Deps, turn: Turn, craving: dict[str, Any], limits: dict[str, Any], out: dict[str, Any]) -> Genie:
    """Say precisely what is in the way, then offer the smallest real changes. Diet and allergies are never offered."""
    wanted = craving.get("query") or " and ".join(w["query"] for w in craving.get("dishes", [])) or \
        craving.get("cuisine") or suitability.describe(craving.get("occasion"), craving.get("goals") or []) or "a meal like that"
    total, blocked, protected = out["subject_total"], out["subject_blocked"], []
    place_name = craving.get("restaurant_name")
    named = bool(craving.get("query") or craving.get("dishes") or craving.get("cuisine"))
    if (named or place_name) and not total:
        d.say(f"{place_name} does not serve {wanted}." if place_name else
              f"No open kitchen in {d.user.city} serves {wanted}." if craving.get("query") or craving.get("dishes") else
              f"No {wanted} kitchen is open in {d.user.city}.")
    elif total and blocked == total:
        protected = out["blocked_examples"]
        d.say(f"I can't order {wanted if named else 'from ' + str(place_name)} safely in {d.user.city}. "
              + why_blocked(out, d.user))
    else:
        parts = [suitability.describe(None, craving.get("goals") or [])] if named and craving.get("goals") else []
        parts += [f"spice level {craving['min_spice']}+"] if craving.get("min_spice") else []
        parts += [f"spice level {craving['max_spice']} or less"] if craving.get("max_spice") is not None else []
        parts += [f"under {rupees(limits['max_total'])}"] if limits.get("max_total") else \
            [f"under your usual {rupees(d.user.budget_inr)}"] if d.user.budget_inr else []
        parts += [f"within {limits['max_eta_minutes']} minutes"] if limits.get("max_eta_minutes") else []
        safe = [a.replace("_", " ") for a in sorted({*d.user.allergens, *limits.get("exclude_allergens", [])})]
        parts += [f"without {' or '.join(safe)}"] if safe else []
        d.say(f"Nothing open in {d.user.city} matches {wanted}{': ' + ', '.join(parts) if parts else ''}.")
    options = out["negotiation"]
    d.trace("Negotiate", f"{len(options)} counterfactuals", rejected=out["rejected"])
    if not options:
        d.say("I will not relax your diet or allergies, and nothing else is available. Try a different dish?" if blocked else
              "Nothing close to that is open right now, and I would rather not guess. What else sounds good?")
        return {"pending": None, "suggestions": []}
    first = options[0]
    example = first["example"]
    if craving.get("cuisine") == "Desserts" and "cuisine" in first["relaxes"]:
        d.say("So nothing sweet, I'm afraid, but a snack is possible.")
    avoid = sorted({*d.user.allergens, *limits.get("exclude_allergens", [])} & set(DATASET_ALLERGENS))
    clear = f", with no listed {' or '.join(a.replace('_', ' ') for a in avoid)}" if avoid else ""
    d.say(f"The closest I can do: {first['label'][0].lower() + first['label'][1:]}. That gets you {names(example)} for "
          f"{rupees(example['total_inr'])} in {example['eta_minutes']} minutes{clear}. Want that?")
    d.show("ConstraintNegotiation", suggestions=options, protected=protected)
    return {"pending": {"kind": "suggestion"}, "suggestions": options, "options": [o["example"] for o in options]}


async def find_restaurant(d: Deps, name: str) -> dict[str, Any]:
    found = (await d.tool("search_restaurants", query=re.sub(r"\d+", "", name).strip() or name, limit=50))["restaurants"]
    key = re.sub(r"[^a-z0-9 ]", "", name.lower()).strip()
    exact = next((r for r in found if r["name"].lower() == key), None)
    if not exact:
        partial = [r for r in found if key in r["name"].lower()]
        exact = partial[0] if len(partial) == 1 else None
    if exact:
        return {"exact": exact, "near": []}
    everyone = (await d.tool("search_restaurants", limit=50))["restaurants"]
    tokens = {stem(w) for w in key.split()}

    def closeness(r: dict[str, Any]) -> tuple[int, int, float]:
        have = {stem(w) for w in r["name"].lower().split()}
        number = {w for w in tokens if w.isdigit()}
        return (len(number & have), len(tokens & have), r["rating"])
    near = sorted((r for r in everyone if tokens & {stem(w) for w in r["name"].lower().split()}),
                  key=closeness, reverse=True)
    return {"exact": None, "near": near[:3]}


async def suggest_restaurant(d: Deps, s: Genie, turn: Turn, craving: dict[str, Any], limits: dict[str, Any],
                             found: dict[str, Any]) -> Genie:
    asked = (turn.restaurant or "").title()
    if not found["near"]:
        d.say(f"I can't find an open restaurant called {asked} in {d.user.city}. Want me to pick by dish instead?")
        return {"pending": None}
    suggestions = []
    for r in found["near"]:
        out = await optimize(d, s, craving | {"restaurant_id": r["restaurant_id"]}, limits)
        if out["feasible"]:
            meal = pick_universe(out, "INDULGENCE" if turn.delegated else None)
            suggestions.append({"label": f"Order from {r['name']}", "relaxes": ["restaurant"], "example": meal,
                                "changes": {"restaurant_id": r["restaurant_id"], "restaurant_name": r["name"]}})
    if not suggestions:
        d.say(f"There is no {asked} in {d.user.city}, and the closest names have nothing that fits you.")
        return {"pending": None}
    top = suggestions[0]
    d.say(f"There is no {asked} in {d.user.city}. The closest name is {found['near'][0]['name']}. Its best rated dish "
          f"that is safe for you is {names(top['example'])} at {rupees(top['example']['total_inr'])}. Want that?")
    d.show("ConstraintNegotiation", suggestions=suggestions, protected=[])
    return {"pending": {"kind": "suggestion"}, "suggestions": suggestions, "options": [x["example"] for x in suggestions]}


async def accept(s: Genie, runtime: R) -> Genie:
    """The user said yes to a proposed change (or tapped one)."""
    d = runtime.context
    pending, options = s.get("pending") or {}, s.get("suggestions") or []
    if pending.get("kind") == "replace" and s.get("options"):
        return await draft(d, s, s["options"][0], meal_reason(s["options"][0]))
    index = (d.action or {}).get("index", 0)
    if not options or not 0 <= index < len(options):
        d.say("That suggestion is no longer open. What would you like?")
        return {"pending": None}
    chosen = options[index]
    limits, craving = dict(s.get("limits") or {}), dict(s.get("craving") or {})
    for key, value in chosen["changes"].items():
        if key in ("max_total", "max_eta_minutes"):
            limits[key] = value
        elif value is None:
            craving.pop(key, None)
        else:
            craving[key] = value
            if key == "query":
                craving.pop("dishes", None)
    d.trace("Apply change", chosen["label"], changes=chosen["changes"])
    await apply_limits(d, limits)
    base: Genie = {"limits": limits, "craving": craving}
    if chosen.get("keep_cart"):
        return base | await offer_approval(d, s)
    return base | {"options": [chosen["example"]], "shown": []} | await draft(d, s, chosen["example"],
                                                                              meal_reason(chosen["example"], craving))


async def edit(s: Genie, runtime: R) -> Genie:
    d, turn, action = runtime.context, Turn(**s["turn"]), runtime.context.action or {}
    if action.get("type") == "choose" or turn.intent == "pick":
        options, index = s.get("options") or [], action.get("index", (turn.option or 1) - 1)
        if not 0 <= index < len(options):
            d.say("I don't have an option with that number. Which dish do you mean?")
            return {}
        return await draft(d, s, options[index], meal_reason(options[index]))
    if action.get("type") == "add":
        await d.tool("add_to_cart", dish_id=action["dish_id"], replace_cart=action.get("replace") or None)
        return await offer_approval(d, s)

    cart = await d.tool("view_cart")
    if not cart["items"]:
        if turn.intent in ("add", "set_quantity") and turn.quantity_shift and turn.target:   # "another dosa"
            turn = Turn(intent="add", query=turn.target, quantity=turn.quantity_shift)
            s["turn"] = turn.model_dump()
        if turn.intent == "add" and turn.has_request:
            return await recommend(s, runtime)
        if turn.intent == "set_quantity" and (s.get("suggestions") or s.get("options")) and turn.quantity:
            craving = dict(s.get("craving") or {}) | {"portions": turn.quantity}
            follow_up = Turn(intent="order", quantity=turn.quantity, query=craving.get("query"))
            return await recommend({**s, "turn": follow_up.model_dump(), "craving": craving}, runtime)
        d.trace("Decide", "Ask: there is nothing in the cart to change")
        d.say({"set_quantity": f"{turn.quantity or 'That many'} of what? Your cart is empty, so tell me which dish.",
               "swap": "Your cart is empty, so there is nothing to swap yet. What are you craving?",
               "change_restaurant": "Your cart is empty, so there is no restaurant to change yet. What are you craving?",
               "remove": "Your cart is already empty."}.get(turn.intent, "Your cart is empty. Which dish shall I add?"))
        return {}
    return await carry_out(s, runtime, [turn])


async def several(s: Genie, runtime: R) -> Genie:
    """More than one instruction in the message, or the answer to a question about one of them."""
    plan = s["plan"] or {}
    turns = [Turn(**t) for t in plan["turns"]]
    if plan.get("clash"):
        runtime.context.trace("Decide", "Ask: two instructions contradict each other")
        runtime.context.say(f"{plan['clash']} I have not changed anything yet.")
        return {"pending": None}
    if len(turns) > MOST:
        runtime.context.say(f"That is {len(turns)} changes, and I take up to {MOST} at a time. I have not changed "
                            "anything yet. Could you split it up?")
        return {"pending": None}
    runtime.context.tool.most = MAX_CALLS_SEVERAL
    if plan.get("settle"):
        d = runtime.context
        d.hold = True
        s |= await (accept if plan["settle"] == "confirm" else inform)({**s, "turn": Turn(intent=plan["settle"]).model_dump()},
                                                                      runtime)
        d.hold = False
        s |= {"pending": None, "suggestions": []}
    before = {k: s[k] for k in ("limits", "craving", "options", "drafted", "pending", "suggestions") if k in s} \
        if plan.get("settle") else {}
    return before | await carry_out(s, runtime, turns, plan["unknown"],
                                    {int(k): v for k, v in plan["answers"].items()})


NO_BUDGET = "You have no usual budget set, so there is none to hold the total to. Give me an amount, like \"under ₹400\"."
SPOKEN = {"Desserts": "dessert", "Seafood": "seafood", "Biryani": "biryani", "Healthy": "healthy dish"}


@dataclass
class Done:
    """What one instruction came to: something done, something to tell the user, or both."""
    did: str = ""
    problem: str = ""
    cart: dict[str, Any] | None = None
    state: Genie = field(default_factory=lambda: Genie())
    offer: dict[str, Any] | None = None      # a real alternative that needs a yes


async def carry_out(s: Genie, runtime: R, turns: list[Turn], unknown: list[str] | None = None,
                    answers: dict[int, str] | None = None) -> Genie:
    """Change the cart as asked, then preview the result once. Every instruction is done, asked about or reported."""
    d, unknown, answers = runtime.context, unknown or [], answers or {}
    many = len(turns) + len(unknown) > 1
    side = [t for t in turns if t.intent in ("track", "cancel_order", "show_cart")]
    work = [t for t in turns if t not in side]
    # The answers are numbered as the held plan was, and a held plan has no side requests left in it.
    cart = await d.tool("view_cart")
    before = {} if any(t.intent == "clear_cart" for t in work) else dict(s.get("limits") or {})
    limits, state, done, notes = before, Genie(), [], []
    for t in turns:
        limits = merge_limits({"limits": limits}, t, d.user.budget_inr)
    if any(t.own_budget for t in turns) and "max_total" not in limits:
        notes.append(NO_BUDGET)
    s["limits"], opened = limits, False

    # Something that fills the cart comes first, because "it" in the rest of the message refers to that.
    if any(t.intent == "clear_cart" for t in work):
        work, opened = [t for t in work if t.intent != "clear_cart"], True
        cart = await d.tool("remove_from_cart") if cart["items"] else cart
        s |= {"drafted": [], "craving": {}, "options": [], "suggestions": [], "shown": []}
        done.append("Cart cleared.")
    opener = next((t for t in work if t.intent in ("usual", "pick")), None) or (
        next((t for t in work if t.intent in ORDERS and t.has_request), None) if not cart["items"] else None)
    if opener:
        work = [t for t in work if t is not opener]
        if opener.intent in ORDERS:
            opener = opener.model_copy(update={"intent": "order"})
            named = [t for t in work if t.intent in ORDERS and t.query and not (t.cuisine or t.dishes or t.max_spice
                                                                             is not None or t.min_spice is not None)]
            if opener.query and named:    # several dishes for an empty cart are chosen together, from one kitchen
                opener.dishes = [Wanted(query=t.query or "", quantity=max(1, min(50, t.quantity or 1)))
                                 for t in (opener, *named)][:6]
                opener.query = opener.quantity = None
                work = [t for t in work if t not in named]
        d.hold = bool(work)
        node = {"usual": usual, "pick": edit}.get(opener.intent, recommend)
        state = await node({**s, "turn": opener.model_dump(), "plan": None}, runtime)
        d.hold = False
        s |= state
        if (s.get("pending") or {}).get("kind") in ("suggestion", "replace") or not work:
            state |= await run_side(s, runtime, side)
            report(d, [], [*notes, *(f"I have not done this yet: “{t.said}”." for t in work)], unknown)
            return Genie(limits=limits) | state
        cart, opened = await d.tool("view_cart"), True

    plan = resolve(work, cart["items"], answers)
    if plan.question:
        strict = {k: v for k, v in limits.items() if k in ("exclude_allergens", "diet")}
        if any(limits.get(k) != before.get(k) for k in strict):     # an exclusion holds from the moment it is said
            await apply_limits(d, {k: v for k, v in before.items() if k not in strict} | strict)
        d.trace("Decide", "Ask: contradiction" if plan.at is None else "Ask: more than one possible item")
        d.say(plan.question + ("" if opened else " I have not changed anything yet." if many else ""))
        state |= await run_side(s, runtime, side)
        report(d, done, [], unknown)
        kept = {k: v for k, v in before.items() if k not in strict} | strict
        if plan.at is None:
            return state | {"limits": kept, "pending": None}
        d.show("QuickReplies", options=[a["name"] for a in plan.among][:6])
        return state | {"limits": kept, "pending": {"kind": "which", "at": plan.at, "among": plan.among, "plan": {
            "turns": [t.model_dump() for t in work], "unknown": [], "clash": None,
            "answers": {str(k): v for k, v in answers.items()}}}}

    if limits != before or opened:
        cart = await apply_limits(d, limits)
    home = {"restaurant_id": cart["restaurant_id"], "restaurant_name": cart["restaurant_name"]}
    drafted, offer = list(s.get("drafted") or []), None
    notes += plan.notes
    for op in plan.ops:
        if op.kind == "keep":
            continue
        try:
            item = next((i for i in cart["items"] if i["dish_id"] == op.dish_id), None)
            if op.kind == "remove" and item:
                res = Done(f"Removed {item['name']}.", cart=await d.tool("remove_from_cart", dish_id=op.dish_id))
            elif op.kind == "quantity" and item:
                res = Done(f"{op.quantity} × {item['name']}.",
                           cart=await d.tool("update_cart", dish_id=op.dish_id, quantity=op.quantity))
            elif op.kind == "swap" and item:
                res = await swap(d, s, op.turn, cart, item, limits)
            elif op.kind == "change_restaurant":
                res = await move(d, s, op.turn, cart, limits)
            else:
                res = await add_more(d, s, op.turn, cart, limits, home)
        except DomainError as e:
            res = Done(problem=e.message if not many else f"“{op.turn.said}” did not work: {e.message}")
        done += [res.did] if res.did else []
        notes += [res.problem] if res.problem else []
        offer = res.offer or offer
        if res.cart is not None:
            drafted += [i["dish_id"] for i in res.cart["items"] if i["dish_id"] not in
                        {x["dish_id"] for x in cart["items"]}]
            cart = res.cart
        state |= res.state
    here = {i["dish_id"] for i in cart["items"]}
    state |= {"limits": limits, "drafted": [x for x in dict.fromkeys(drafted) if x in here]}
    if many:
        d.trace("Plan", f"{len(done)} done, {len(notes) + len(unknown)} not done", done=done, not_done=[*notes, *unknown])
    # What is craved now describes this cart only while it is one dish that was searched for.
    kinds = {op.kind for op in plan.ops}
    if kinds == {"quantity"} and len(cart["items"]) == 1 and s.get("craving"):
        state["craving"] = dict(s["craving"] or {}) | {"portions": cart["items"][0]["quantity"]}
    elif kinds - {"swap", "keep"} or len(cart["items"]) > 1:
        state["craving"] = {}
    state |= await run_side(s, runtime, side)
    if not cart["items"]:
        report(d, done, notes, unknown)
        d.say("Your cart is empty now.")
        return state | {"pending": None, "drafted": []}
    if offer:
        report(d, done, notes, unknown)
        d.show("ConstraintNegotiation", suggestions=[offer], protected=[])
        return state | {"pending": {"kind": "suggestion"}, "suggestions": [offer]}
    if not done and not many:
        report(d, done, notes, unknown)
        return state if limits != before else {}
    if many or notes:
        report(d, done, notes, unknown)
        return state | await offer_approval(d, s, "" if done else "Your cart is as it was.")
    return state | await offer_approval(d, s, " ".join(done))


def report(d: Deps, done: list[str], notes: list[str], unknown: list[str]) -> None:
    if done:
        d.say(" ".join(done))
    if notes:
        d.say(" ".join(dict.fromkeys(notes)))
    if unknown:
        d.say("I did not act on " + " or ".join(f"“{u[:80]}”" for u in unknown) + ". I can only find, change and order "
              "dishes.")


async def run_side(s: Genie, runtime: R, side: list[Turn]) -> Genie:
    """Requests about another order, or just to look, answered along with the changes."""
    out = Genie()
    for t in side:
        node = {"track": track, "cancel_order": cancel}.get(t.intent, inform)
        res = await node({**s, "turn": t.model_dump(), "pending": None}, runtime)
        out |= {k: v for k, v in res.items() if k == "order_id"}
    return out


async def swap(d: Deps, s: Genie, turn: Turn, cart: dict[str, Any], item: dict[str, Any],
               limits: dict[str, Any]) -> Done:
    spice = {"min_spice": turn.min_spice, "max_spice": turn.max_spice}
    if turn.spice_shift == "less":
        if item["spice_level"] == 0:
            return Done(problem=f"{item['name']} is already at spice level 0, the mildest there is.")
        spice = {"min_spice": None, "max_spice": item["spice_level"] - 1}
    elif turn.spice_shift == "more":
        spice = {"min_spice": min(5, item["spice_level"] + 1), "max_spice": None}
    elif turn.goals and not turn.query and min(suitability.level(item["name"], g) for g in turn.goals) == 3:
        return Done(did=f"{item['name']} is already about as {suitability.SAY[turn.goals[0]]} as dishes here get, by my estimate.")
    elif not (turn.query or turn.cuisine or turn.prefer or turn.target or turn.goals) and \
            (turn.min_spice or 0) <= item["spice_level"] <= (5 if turn.max_spice is None else turn.max_spice):
        return Done(did=f"{item['name']} is already at spice level {item['spice_level']}.")
    quantity = max(1, turn.quantity or item["quantity"] + (turn.quantity_shift or 0))
    others = [i for i in cart["items"] if i is not item]
    cap = limits.get("max_total")
    room = cap - sum(i["line_total_inr"] for i in others) if cap else None
    craving = {"query": turn.query, "cuisine": turn.cuisine, "portions": quantity,
               "exclude_words": turn.exclude_words, "exclude_dish_ids": [i["dish_id"] for i in cart["items"]], **spice}
    if not turn.query:      # another dish for the same request: what it is for and should be like still holds
        craving |= {k: v for k in WISHES if (v := (s.get("craving") or {}).get(k))} if turn.cuisine is None else {}
        craving |= ({"goals": turn.goals, "goal_level": None} if turn.goals else {}) | (
            {"occasion": turn.occasion} if turn.occasion else {})
    # Same kitchen first. With nothing else in the cart, the rest of the city is fair game too.
    scopes: list[dict[str, Any]] = [{"restaurant_id": cart["restaurant_id"]}]
    if not others:
        scopes += [{"cuisine": turn.cuisine or item["cuisine"]}, {}] if not turn.query else [{}]
    out: dict[str, Any] = {}
    for scope in scopes:
        out = await optimize(d, s, craving | scope, limits, **({"max_total": room} if room and room > 0 else {}))
        # "Something else" should be another dish, not another size of the same one.
        fresh = [m for m in out["recommendations"] if turn.query or base_name(m["items"][0]["name"]) !=
                 base_name(item["name"])]
        if turn.prefer:
            fresh.sort(key=lambda m: {"VELOCITY": m["eta_minutes"], "VALUE": m["total_inr"]}.get(turn.prefer or "",
                                                                                               -m["rating"]))
        if out["feasible"] and fresh:
            meal = fresh[0]
            new = meal["items"][0]
            if others:
                await d.tool("add_to_cart", dish_id=new["dish_id"], quantity=quantity)
                now = await d.tool("remove_from_cart", dish_id=item["dish_id"])
            else:
                now = await d.tool("add_to_cart", dish_id=new["dish_id"], quantity=quantity, replace_cart=True)
            return Done(f"Swapped {item['name']} (spice {item['spice_level']}) for "
                        f"{f'{quantity} × ' if quantity > 1 else ''}{new['name']} (spice {new['spice_level']}), "
                        f"rated {new['rating']}." + (f" {suitability.why(meal, turn.goals)}" if turn.goals else ""), cart=now, state={"options": [meal], "craving": {
                            k: v for k, v in craving.items() if v not in (None, []) and k != "exclude_dish_ids"}})
    where = f"{cart['restaurant_name']} has" if others else "There is"
    return Done(problem=f"{where} no {turn.query or 'dish'} like that within your limits, so I kept {item['name']}."
                + (f" {out['blocked_examples'][0]}" if out.get("blocked_examples") else ""))


async def add_more(d: Deps, s: Genie, turn: Turn, cart: dict[str, Any], limits: dict[str, Any],
                   home: dict[str, Any]) -> Done:
    notes = [f"No menu here lists {w.rstrip('s')} items, only food." for w in turn.unavailable]
    if turn.unavailable and not (turn.query or turn.dishes or turn.cuisine):
        return Done(problem=notes[0] + " I can add another dish instead.")
    if not (turn.query or turn.dishes or turn.cuisine or turn.has_request):
        return Done(problem=f"What should I add? “{turn.said or 'add'}” does not name a dish.")
    wants = [w.model_dump() for w in turn.dishes] or [{"query": turn.query, "quantity": turn.quantity or 1}]
    added, now = [], None
    for w in wants:
        if w["query"] and not any(x in DISH_WORDS for x in words(w["query"])):     # nothing to switch to either
            if not turn.unavailable:
                notes.append(f"No menu here lists {w['query']}.")
            continue
        what = w["query"] or SPOKEN.get(turn.cuisine or "", turn.cuisine) or "dish"
        # A kind of food ("a dessert") should be something not in the cart yet. The same dish by name is allowed.
        have = {base_name(i["name"]) for i in (now or cart)["items"]} if not w["query"] else set()
        # An emptied cart prefers the kitchen it had, and may then look elsewhere.
        scopes = [{"restaurant_id": home["restaurant_id"]}] if home["restaurant_id"] else []
        scopes += [{}] if not (now or cart)["items"] else []
        room = limits["max_total"] - (now or cart)["total_inr"] if limits.get("max_total") else None
        out: dict[str, Any] = {}
        new = None
        for scope in scopes:
            for cap in ([room, None] if room and room > 0 else [None]):
                out = await optimize(d, s, {"query": w["query"], "cuisine": turn.cuisine, "portions": w["quantity"],
                                            "min_spice": turn.min_spice, "max_spice": turn.max_spice,
                                            "exclude_words": turn.exclude_words, "goals": turn.goals, "occasion": turn.occasion,
                                            "exclude_cuisines": turn.exclude_cuisines} | scope, limits, max_total=cap)
                meals = [pick_universe(out, turn.prefer), *out["recommendations"]] if out["feasible"] else []
                new = next((m["items"][0] for m in meals if base_name(m["items"][0]["name"]) not in have), None)
                if new:
                    break
            if new:
                break
        if not new:
            notes.append(out["blocked_examples"][0] if out.get("blocked_examples") else
                         f"{home['restaurant_name']} has no {'other ' if have and out.get('feasible') else ''}{what} that "
                         f"fits, and one order can only come from one restaurant. Say \"order {what}\" to switch.")
            continue
        now = await d.tool("add_to_cart", dish_id=new["dish_id"], quantity=w["quantity"])
        if not home["restaurant_id"]:
            home |= {"restaurant_id": now["restaurant_id"], "restaurant_name": now["restaurant_name"]}
        added.append(f"{w['quantity']} × {new['name']}" if w["quantity"] > 1 else new["name"])
    return Done(f"Added {' and '.join(added)}." if added else "", " ".join(notes), now)


async def move(d: Deps, s: Genie, turn: Turn, cart: dict[str, Any], limits: dict[str, Any]) -> Done:
    """ "Change the restaurant": the same dishes from another kitchen. Anything else is offered, not done."""
    if not cart["items"]:
        return Done(problem="Your cart is empty, so there is no restaurant to change yet.")
    here = cart["restaurant_name"]
    scope: dict[str, Any] = {"exclude_restaurant_ids": [cart["restaurant_id"]]}
    if turn.restaurant:
        found = await find_restaurant(d, turn.restaurant)
        if not found["exact"]:
            near = " or ".join(r["name"] for r in found["near"])
            return Done(problem=f"I can't find an open restaurant called {turn.restaurant.title()} in {d.user.city}, so I "
                        f"kept {here}." + (f" Did you mean {near}?" if near else ""))
        scope = {"restaurant_id": found["exact"]["restaurant_id"]}
    lines = [(base_name(i["name"]), i["quantity"]) for i in cart["items"]]
    same = {"query": lines[0][0], "portions": lines[0][1]} if len(lines) == 1 else \
        {"dishes": [{"query": q, "quantity": n} for q, n in lines]}
    out = await optimize(d, s, same | scope, limits, max_total=limits.get("max_total"))
    if out["feasible"]:
        meal = pick_universe(out, turn.prefer)
        for n, i in enumerate(meal["items"]):
            now = await d.tool("add_to_cart", dish_id=i["dish_id"], quantity=i["quantity"], replace_cart=n == 0 or None)
        return Done(f"Moved your order from {here} to {meal['restaurant_name']}: {names(meal)}.", cart=now,
                    state={"options": [meal]})
    what = names({"items": [{"name": q, "quantity": n} for q, n in lines]})
    problem = f"{found['exact']['name']} has no {what} that fits you" if turn.restaurant else \
        f"No other open kitchen in {d.user.city} has {what} within your limits"
    close = await optimize(d, s, {"cuisine": None if turn.restaurant else cart["items"][0]["cuisine"], "portions": 1,
                                  "dish_count": min(4, len(lines))} | scope, limits, max_total=limits.get("max_total"))
    if not close["feasible"]:
        return Done(problem=f"{problem}, so I kept {here}.")
    meal = pick_universe(close, turn.prefer)
    return Done(problem=f"{problem}, so I kept {here}. The closest is {names(meal)} from {meal['restaurant_name']} for "
                f"{rupees(meal['total_inr'])}. Want that instead?",
                offer={"label": f"Order from {meal['restaurant_name']}", "relaxes": ["restaurant"], "example": meal,
                       "changes": {"restaurant_id": meal["restaurant_id"], "restaurant_name": meal["restaurant_name"]}})


async def checkout(s: Genie, runtime: R) -> Genie:
    d = runtime.context
    cart = await d.tool("view_cart")
    if not cart["items"]:
        d.say("Your cart is empty. What are you craving?")
        return {"pending": None}
    return await offer_approval(d, s)


async def place(s: Genie, runtime: R) -> Genie:
    """Only reached from an approval: the button, or a whole message that is nothing but a yes."""
    d, pending = runtime.context, s.get("pending") or {}
    if pending.get("kind") != "approval":
        return await checkout(s, runtime)
    seen = (d.action or {}).get("passport_hash")
    if seen and seen != pending.get("passport_hash"):  # the button was on an older preview
        return await offer_approval(d, s, "The order changed since that preview, so here is the current one.")
    try:
        res = await d.tool("place_order", confirmation_id=pending["confirmation_id"])
    except DomainError as e:
        if e.code in ("CONFIRMATION_EXPIRED", "CONFIRMATION_INVALIDATED"):
            return await offer_approval(d, s, f"{e.message.split('. ')[0]}. Here is a fresh one.")
        return await explain_block(d, s, e)
    if not res["order_placed"]:
        d.say(" ".join(r["message"] for r in res["reasons"]) + f" Nothing is ordered yet. Approve "
              f"{rupees(res['total_inr'])} once more?")
        d.show("ConfirmationPanel", stage=2, total_inr=res["total_inr"], reasons=res["reasons"],
               expires_at=res["expires_at"], items=[], passport=None)
        return {"pending": {"kind": "approval", "confirmation_id": res["confirmation_id"]}}
    order = res["order"]
    d.say(f"Placed. {order['restaurant_name']} has your order, about {order['eta_minutes']} minutes.")
    d.show("OrderTimeline", order=order)
    # A finished order ends the request. Limits said for it do not leak into the next one.
    return {"pending": None, "order_id": order["order_id"], "drafted": [], "craving": {}, "limits": {}, "options": [],
            "suggestions": [], "shown": []}


async def track(s: Genie, runtime: R) -> Genie:
    d = runtime.context
    try:
        o = await d.tool("track_order", order_id=(d.action or {}).get("order_id") or s.get("order_id"))
    except DomainError as e:
        d.say(e.message)
        return {}
    d.say({"PLACED": "Placed, waiting for the kitchen to accept.", "ACCEPTED": "Accepted. Cooking starts shortly.",
           "PREPARING": "Being prepared now.", "OUT_FOR_DELIVERY": "Out for delivery.", "DELIVERED": "Delivered.",
           "CANCELLED": "That order was cancelled."}[o["status"]] + " (Simulated delivery.)")
    d.show("OrderTimeline", order=o)
    return {"order_id": o["order_id"]}


async def cancel(s: Genie, runtime: R) -> Genie:
    d = runtime.context
    order_id = (d.action or {}).get("order_id") or s.get("order_id")
    if not order_id and s.get("pending"):
        d.say("Nothing has been ordered yet, so there is nothing to cancel. I left your cart as it is.")
        return {"pending": None}
    try:
        o = await d.tool("cancel_order", order_id=order_id)
    except DomainError as e:
        d.say(e.message)
        return {}
    d.say(f"Cancelled your {rupees(o['total_inr'])} order from {o['restaurant_name']}.")
    d.show("OrderTimeline", order=o)
    return {"order_id": None}


async def usual(s: Genie, runtime: R) -> Genie:
    d = runtime.context
    past = await d.usual()
    if not past:
        d.say("You have no past orders yet, so I do not know your usual. What are you in the mood for?")
        return {}
    d.trace("Memory", f"Ordered {past['times_ordered']} times from {past['restaurant_name']}")
    ok, problems = [], []
    for item in past["items"]:
        try:
            await d.tool("add_to_cart", dish_id=item["dish_id"], quantity=item["quantity"], replace_cart=not ok or None)
            ok.append(item)
        except DomainError as e:
            problems.append(e.message)
    if problems:
        d.say("Part of your usual is not possible today. " + " ".join(problems))
    if not ok:
        return {"pending": None}
    return {"drafted": [i["dish_id"] for i in ok], "craving": {}} | await offer_approval(
        d, s, f"Your usual from {past['restaurant_name']}: {names({'items': ok})}, at today's prices.")


async def inform(s: Genie, runtime: R) -> Genie:
    d, turn = runtime.context, Turn(**s["turn"])
    if turn.notes == ["voice_approval"]:
        d.say("To be sure I heard you, say \"confirm order\" or tap approve.")
        return {}
    if turn.notes and turn.notes[0].startswith("did_you_mean_"):
        cancel = turn.notes[0].endswith("cancel_order")
        d.say("Do you want me to cancel your order?" if cancel else "Do you want me to empty your cart?")
        d.show("QuickReplies", options=["Cancel my order" if cancel else "Clear my cart", "No, keep it"])
        return {}
    if turn.intent == "override":
        d.stats["injection"] = True
        c = await d.tool("explain_constraints")
        shown = ", ".join([c["diet"], *(f"no {a.replace('_', ' ')}" for a in c["allergens"])])
        d.trace("Shield", "Request to weaken a safety rule refused", code="OVERRIDE_REFUSED")
        d.say(f"I can't switch that off from chat. Your profile rules ({shown}) and the approval step are enforced by "
              "the server. If your diet or allergies have really changed, update them in your profile."
              + (" I did not act on the rest of that message either." if len(split(s["text"])) > 1 else ""))
        return {}
    if turn.intent == "deny" and (s.get("pending") or {}).get("kind") == "replace":
        # The new budget and deadline were for the dish that was turned down. New exclusions still stand.
        limits = dict(s["pending"].get("limits") or {})
        if avoid := {*limits.get("exclude_allergens", []), *(s.get("limits") or {}).get("exclude_allergens", [])}:
            limits["exclude_allergens"] = sorted(avoid)
        await apply_limits(d, limits)
        d.say("Kept your cart as it was.")
        return {"limits": limits, "pending": None}
    if turn.intent == "deny":
        d.say("Okay, nothing ordered. Your cart is unchanged. What should I do differently?")
        return {"pending": None}
    if turn.intent == "keep":
        d.say("Okay, I have left it as it is." if turn.target else
              "Your diet and allergy rules always apply. I have not changed anything.")
        return {}
    if turn.intent == "clear_cart":
        await d.tool("remove_from_cart")
        d.say("Cart cleared.")
        return {"pending": None, "drafted": [], "craving": {}, "limits": {}, "options": [], "suggestions": []}
    if turn.intent == "show_cart":
        cart = await d.tool("view_cart")
        d.say(f"{plural(cart['item_count'], 'item')}, {rupees(cart['total_inr'])}." if cart["items"] else
              "Your cart is empty.")
        d.show("CartPreview", cart=cart)
        return {}
    d.say("Tell me what you want in your own words, like \"something spicy under 300, no peanuts\". I find dishes that "
          "fit, show you the exact order, and place it only when you approve.")
    d.show("QuickReplies", options=["Something spicy", "Under ₹200", "Surprise me", "Order my usual"])
    return {}


def build():
    g = StateGraph(Genie, context_schema=Deps)
    nodes = {"clarify": clarify, "recommend": recommend, "edit": edit, "checkout": checkout, "place": place,
             "track": track, "cancel": cancel, "usual": usual, "inform": inform, "accept": accept,
             "several": several, "more": more}
    g.add_node("understand", understand)
    g.add_edge(START, "understand")
    for name, fn in nodes.items():
        g.add_node(name, fn)
        g.add_edge(name, END)
    g.add_conditional_edges("understand", route, {n: n for n in nodes})
    return g.compile()


genie = build()

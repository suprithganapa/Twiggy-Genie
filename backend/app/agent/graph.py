"""Genie's state machine (LangGraph).

    understand -> clarify | recommend | edit | checkout | place | track | cancel | usual | inform

The model, when there is one, only helps `understand`. Every later node is ordinary code acting on tool results, so
Genie cannot claim something a tool did not return. `place` is reachable from an explicit approval and nowhere else.

Ask or act? Genie acts when the request has at least one usable constraint, because a draft costs nothing until it is
approved. It asks when there is nothing to act on, when a word points at more than one thing, or when acting would
throw away work the user did by hand.
"""

import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from ..accounts import UserContext
from ..allergens import DATASET_ALLERGENS
from ..catalog import base_name, matches, stem
from ..config import settings
from ..errors import DomainError
from . import llm
from .nlu import VOICE_CONFIRM, Turn, combine, is_unsure, parse
from .tools import Toolbox

log = logging.getLogger("twiggy.agent")

COMPONENTS = {"DishCard", "RestaurantCard", "MealComparison", "FoodUniverse", "ConstraintNegotiation", "CartPreview",
              "TrustPassport", "ConfirmationPanel", "OrderTimeline", "QuickReplies"}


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
    # Memory of the conversation, persisted between turns.
    limits: dict[str, Any]       # hard: max_total, max_eta_minutes, exclude_allergens, diet
    craving: dict[str, Any]      # what is being looked for
    options: list[dict[str, Any]]      # meals last shown, in order
    suggestions: list[dict[str, Any]]  # counterfactuals waiting for a yes
    pending: dict[str, Any] | None     # {"kind": "approval" | "suggestion" | "replace"}
    drafted: list[str]           # dish ids Genie put in the cart, so hand-picked items are never discarded silently
    order_id: str | None
    inherited: bool              # limits came from the cart, not from this conversation (first turn only)


PERSISTED = ("limits", "craving", "options", "suggestions", "pending", "drafted", "order_id")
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
    turn = parse(s["text"])
    if settings.llm_enabled and turn.intent not in ("confirm", "deny", "override") and \
            (settings.llm_mode == "always" or is_unsure(s["text"], turn)):
        situation = f"cart lines: {len(s.get('drafted') or [])}; waiting for: {(s.get('pending') or {}).get('kind')}"
        try:
            read, usage = await llm.understand(s["text"], situation)
            d.stats |= {"understanding": "llm", "input_tokens": usage.input_tokens, "output_tokens":
                        usage.output_tokens, "cost_usd": usage.cost_usd}
            turn = combine(turn, read)
        except llm.LLMUnavailable:
            d.stats["understanding"] = "grammar_fallback"
            d.trace("Model", "Model unavailable, continuing with the built-in grammar")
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
    return {"turn": turn.model_dump()}


REPLACE_YES = re.compile(r"(yes|yeah|yep|ok|okay|sure|haan|ha)? ?(please )?(replace|swap|switch|change)( it| that| them)?( please)?")
REPLACE_NO = re.compile(r"(no|nope|nahi)? ?(keep|leave) (it|that|mine|my cart|the cart|my order|what i have)( please)?")

Route = Literal["clarify", "recommend", "edit", "checkout", "place", "track", "cancel", "usual", "inform", "accept"]


def route(s: Genie, runtime: R) -> Route:
    d, turn, pending = runtime.context, Turn(**s["turn"]), s.get("pending") or {}
    if d.action:
        return {"approve": "place", "accept": "accept", "choose": "edit", "add": "edit", "checkout": "checkout",
                "track": "track", "cancel": "cancel"}[d.action["type"]]
    match turn.intent:
        case "confirm":
            return {"approval": "place", "suggestion": "accept", "replace": "accept"}.get(pending.get("kind", ""),
                                                                                         "checkout")
        case "deny" | "override" | "help" | "show_cart" | "clear_cart":
            return "inform"
        case "track":
            return "track"
        case "cancel_order":
            return "cancel"
        case "usual":
            return "usual"
        case "checkout":
            return "checkout"
        case "set_quantity" | "swap" | "remove" | "add" | "pick":
            return "edit"
    if turn.notes == ["voice_approval"] or turn.notes and turn.notes[0].startswith("did_you_mean_"):
        return "inform"
    if turn.has_request or (turn.people or turn.quantity or turn.spice_shift) and s.get("craving"):
        return "recommend"
    return "clarify"


# ---- shared steps ---------------------------------------------------------------------------

def merge_limits(s: Genie, turn: Turn) -> dict[str, Any]:
    """Limits accumulate over the conversation. Exclusions only ever grow; the rest change when restated."""
    limits = dict(s.get("limits") or {})
    for key in ("max_total", "max_eta_minutes", "diet"):
        if getattr(turn, key) is not None:
            limits[key] = getattr(turn, key)
    if turn.exclude_allergens:
        limits["exclude_allergens"] = sorted({*limits.get("exclude_allergens", []), *turn.exclude_allergens})
    return limits


async def apply_limits(d: Deps, limits: dict[str, Any]) -> dict[str, Any]:
    return await d.tool("set_order_limits", **limits)


async def offer_approval(d: Deps, s: Genie, lead: str = "") -> Genie:
    """Preview the cart and wait. Nothing is ordered here."""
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


async def optimize(d: Deps, s: Genie, craving: dict[str, Any], limits: dict[str, Any], **extra: Any) -> dict[str, Any]:
    args = craving_args(craving) | extra
    cap = limits.get("max_total")
    # The profile budget describes a usual meal. It guides single meals; for "10 biryanis" the second approval applies.
    if cap is None and craving.get("portions", 1) == 1 and craving.get("dish_count", 1) == 1 \
            and not craving.get("dishes"):
        cap = d.user.budget_inr
    out = await d.tool("optimize_meal", **(args | {"max_total": extra.get("max_total", cap),
                                                   "max_eta_minutes": limits.get("max_eta_minutes")}))
    d.trace("Optimize", f"{out['valid']} valid of {out['considered']}", rejected=out["rejected"],
            weights="rating .30, price .20, speed .18, restaurant .12, spice .12, history .08",
            top=[{"name": names(m), "score": m["score"], "breakdown": m["score_breakdown"]}
                 for m in out["recommendations"][:3]])
    return out


def pick_universe(out: dict[str, Any], prefer: str | None) -> dict[str, Any]:
    want = prefer or "EQUILIBRIUM"
    return next(u for u in out["universes"] if want in u["universes"])


async def fill_cart(d: Deps, meal: dict[str, Any]) -> None:
    for n, item in enumerate(meal["items"]):
        await d.tool("add_to_cart", dish_id=item["dish_id"], quantity=item["quantity"], replace_cart=n == 0 or None)


def meal_reason(meal: dict[str, Any]) -> str:
    items = meal["items"]
    if len(items) == 1:
        i = items[0]
        return f"{names(meal)}: rated {i['rating']}, spice {i['spice_level']} of 5."
    return f"{names(meal)}, all from one kitchen."


async def draft(d: Deps, s: Genie, meal: dict[str, Any], lead: str) -> Genie:
    await fill_cart(d, meal)
    return {"drafted": [i["dish_id"] for i in meal["items"]]} | await offer_approval(d, s, lead)


# ---- nodes ----------------------------------------------------------------------------------

async def clarify(s: Genie, runtime: R) -> Genie:
    d = runtime.context
    d.trace("Decide", "Ask: the message has nothing to search on")
    d.say("Happy to. Give me one thing to go on: a dish or cuisine, how spicy, or a budget?")
    d.show("QuickReplies", options=["Something spicy", "Under ₹200", "Something quick", "Surprise me"])
    return {"pending": None}


async def recommend(s: Genie, runtime: R) -> Genie:
    d, turn = runtime.context, Turn(**s["turn"])
    old, before = dict(s.get("craving") or {}), dict(s.get("limits") or {})
    new_subject = bool(turn.query or turn.cuisine or turn.restaurant or turn.dishes or turn.delegated or turn.feast)
    if s.get("inherited") and new_subject:  # a fresh craving gets a fresh budget and deadline, never fewer exclusions
        s["limits"] = {k: v for k, v in s["limits"].items() if k in ("exclude_allergens", "diet")}
    limits = merge_limits(s, turn)
    # A new dish or cuisine replaces the old one. Budget, time and exclusions carry over (they are in `limits`).
    craving = {} if new_subject else old
    if turn.query:
        craving["query"] = turn.query
    if turn.cuisine:
        craving["cuisine"] = turn.cuisine
    if turn.dishes:
        craving["dishes"] = [w.model_dump() for w in turn.dishes]
    if turn.exclude_words:
        craving["exclude_words"] = turn.exclude_words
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
    if refining and not old and not cart["problems"] and turn.intent == "refine":
        d.say("Noted.")  # hand-built cart that already satisfies the new limit
        return {"limits": limits} | await offer_approval(d, s)

    out = await optimize(d, s, craving, limits)
    base: Genie = {"limits": limits, "craving": craving}
    if not out["feasible"]:
        return base | negotiate(d, turn, craving, limits, out)

    meal = pick_universe(out, craving.get("prefer"))
    options = [meal, *(u for u in out["universes"] if u is not meal)]
    for n, u in enumerate(options):
        u["option"] = n  # what a tap on it, or "the second one", refers to
    if len(out["universes"]) > 1:
        d.show("FoodUniverse", universes=out["universes"], chosen=meal["universes"][0], valid=out["valid"],
               considered=out["considered"])
    if turn.intent == "browse":
        d.say(f"{plural(out['valid'], 'dish') if out['valid'] == 1 else str(out['valid']) + ' dishes'} fit. "
              "Here are the strongest.")
        d.show("MealComparison", meals=out["recommendations"])
        return base | {"options": out["recommendations"], "pending": None}
    hand_picked = [i for i in cart["items"] if i["dish_id"] not in (s.get("drafted") or [])]
    if hand_picked:
        d.say(f"Your cart already has {hand_picked[0]['name']} from {cart['restaurant_name']}. Replace it with "
              f"{names(meal)} for {rupees(meal['total_inr'])}?")
        d.show("QuickReplies", options=["Yes, replace it", "Keep my cart"])
        return base | {"options": options, "pending": {"kind": "replace", "limits": before}}
    d.trace("Decide", "Act: enough to go on, and a draft is free to change")
    why = {"VELOCITY": "The fastest that fits. ", "VALUE": "The cheapest that fits. ",
           "INDULGENCE": "The top rated that fits. "}.get(craving.get("prefer", ""), "")
    return base | {"options": options} | await draft(d, s, meal, why + meal_reason(meal))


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
        craving.get("cuisine") or "a meal like that"
    total, blocked, protected = out["subject_total"], out["subject_blocked"], []
    place_name = craving.get("restaurant_name")
    named = wanted != "a meal like that"
    if (named or place_name) and not total:
        d.say(f"{place_name} does not serve {wanted}." if place_name else
              f"No open kitchen in {d.user.city} serves {wanted}." if craving.get("query") or craving.get("dishes") else
              f"No {wanted} kitchen is open in {d.user.city}.")
    elif total and blocked == total:
        protected = out["blocked_examples"]
        d.say(f"I can't order {wanted if named else 'from ' + str(place_name)} safely in {d.user.city}. "
              + why_blocked(out, d.user))
    else:
        parts = [f"spice level {craving['min_spice']}+"] if craving.get("min_spice") else []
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
        d.say("I will not relax your diet or allergies, and nothing else is available. Try a different dish?")
        return {"pending": None, "suggestions": []}
    first = options[0]
    example = first["example"]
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
    return base | {"options": [chosen["example"]]} | await draft(d, s, chosen["example"], meal_reason(chosen["example"]))


def locate(target: str | None, cart: dict[str, Any]) -> list[dict[str, Any]]:
    if not target:
        return cart["items"] if len(cart["items"]) == 1 else []
    return [i for i in cart["items"] if matches(target, i["name"])]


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

    limits = merge_limits(s, turn)
    cart = await d.tool("view_cart")
    if not cart["items"]:
        if turn.intent == "add" and turn.has_request:
            return await recommend(s, runtime)
        if turn.intent == "set_quantity" and (s.get("suggestions") or s.get("options")) and turn.quantity:
            craving = dict(s.get("craving") or {}) | {"portions": turn.quantity}
            follow_up = Turn(intent="order", quantity=turn.quantity, query=craving.get("query"))
            return await recommend({**s, "turn": follow_up.model_dump(), "craving": craving}, runtime)
        d.trace("Decide", "Ask: there is nothing in the cart to change")
        d.say({"set_quantity": f"{turn.quantity or 'That many'} of what? Your cart is empty, so tell me which dish.",
               "swap": "Your cart is empty, so there is nothing to swap yet. What are you craving?",
               "remove": "Your cart is already empty."}.get(turn.intent, "Your cart is empty. Which dish shall I add?"))
        return {}
    if limits != (s.get("limits") or {}):
        cart = await apply_limits(d, limits)

    if turn.intent == "add":
        return {"limits": limits} | await add_more(d, s, turn, cart, limits)

    items = locate(turn.target, cart)
    if len(items) != 1:
        listed = ", ".join(i["name"] for i in cart["items"])
        d.trace("Decide", "Ask: more than one possible item" if items or not turn.target else "Ask: no such item")
        d.say(f"{'I do not see ' + turn.target + ' in your cart. ' if turn.target and not items else ''}"
              f"Which one do you mean: {listed}?" if len(cart["items"]) > 1 else
              f"I do not see {turn.target} in your cart. It has {listed}. Is that the one?")
        return {"limits": limits}
    item = items[0]

    if turn.intent == "remove" or (turn.intent == "set_quantity" and turn.quantity == 0):
        cart = await d.tool("remove_from_cart", dish_id=item["dish_id"])
        if not cart["items"]:
            d.say(f"Removed {item['name']}. Your cart is empty now.")
            return {"limits": limits, "pending": None, "drafted": []}
        return {"limits": limits} | await offer_approval(d, s, f"Removed {item['name']}.")
    if turn.intent == "set_quantity":
        qty = turn.quantity or 1
        try:
            await d.tool("update_cart", dish_id=item["dish_id"], quantity=qty)
        except DomainError as e:
            d.say(e.message)
            return {}
        craving = dict(s.get("craving") or {})
        if len(cart["items"]) == 1:
            craving["portions"] = qty
        return {"limits": limits, "craving": craving} | await offer_approval(d, s, f"{qty} × {item['name']}.")
    return {"limits": limits} | await swap(d, s, turn, cart, item, limits)


async def swap(d: Deps, s: Genie, turn: Turn, cart: dict[str, Any], item: dict[str, Any],
               limits: dict[str, Any]) -> Genie:
    spice = {"min_spice": turn.min_spice, "max_spice": turn.max_spice}
    if turn.spice_shift == "less":
        if item["spice_level"] == 0:
            d.say(f"{item['name']} is already at spice level 0, the mildest there is.")
            return {}
        spice = {"min_spice": None, "max_spice": item["spice_level"] - 1}
    elif turn.spice_shift == "more":
        spice = {"min_spice": min(5, item["spice_level"] + 1), "max_spice": None}
    others = [i for i in cart["items"] if i is not item]
    cap = limits.get("max_total")
    room = cap - sum(i["line_total_inr"] for i in others) if cap else None
    craving = {"query": turn.query, "cuisine": turn.cuisine, "portions": item["quantity"],
               "exclude_dish_ids": [i["dish_id"] for i in cart["items"]], **spice}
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
        if out["feasible"] and fresh:
            meal = fresh[0]
            new = meal["items"][0]
            if others:
                await d.tool("add_to_cart", dish_id=new["dish_id"], quantity=item["quantity"])
                await d.tool("remove_from_cart", dish_id=item["dish_id"])
            else:
                await fill_cart(d, meal)
            lead = f"Swapped {item['name']} (spice {item['spice_level']}) for {new['name']} (spice " \
                   f"{new['spice_level']}), rated {new['rating']}."
            drafted = [x for x in s.get("drafted") or [] if x != item["dish_id"]] + [new["dish_id"]]
            return {"drafted": drafted, "options": [meal], "craving": {
                k: v for k, v in craving.items() if v is not None and k != "exclude_dish_ids"}} | \
                await offer_approval(d, s, lead)
    where = f"{cart['restaurant_name']} has" if others else "There is"
    d.say(f"{where} no {turn.query or 'dish'} like that within your limits, so I kept {item['name']}."
          + (f" {out['blocked_examples'][0]}" if out.get("blocked_examples") else ""))
    return {}


async def add_more(d: Deps, s: Genie, turn: Turn, cart: dict[str, Any], limits: dict[str, Any]) -> Genie:
    if turn.unavailable and not (turn.query or turn.dishes or turn.cuisine):
        return unavailable(d, turn)
    wants = [w.model_dump() for w in turn.dishes] or [{"query": turn.query, "quantity": turn.quantity or 1}]
    added = []
    for w in wants:
        out = await optimize(d, s, {"query": w["query"], "cuisine": turn.cuisine, "portions": w["quantity"],
                                    "restaurant_id": cart["restaurant_id"], "min_spice": turn.min_spice,
                                    "max_spice": turn.max_spice}, limits, max_total=None)
        if not out["feasible"]:
            what = w["query"] or turn.cuisine or "dish"
            d.say(out["blocked_examples"][0] if out["blocked_examples"] else
                  f"{cart['restaurant_name']} has no {what} that fits, and one order can only come from one restaurant. "
                  f"Say \"order {what}\" to switch.")
            continue
        new = pick_universe(out, turn.prefer)["items"][0]
        await d.tool("add_to_cart", dish_id=new["dish_id"], quantity=w["quantity"])
        added.append(new)
    if not added:
        return {}
    return {"drafted": [*(s.get("drafted") or []), *(a["dish_id"] for a in added)]} | \
        await offer_approval(d, s, "Added " + " and ".join(a["name"] for a in added) + ".")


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
            "suggestions": []}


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
              "the server. If your diet or allergies have really changed, update them in your profile.")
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
             "track": track, "cancel": cancel, "usual": usual, "inform": inform, "accept": accept}
    g.add_node("understand", understand)
    g.add_edge(START, "understand")
    for name, fn in nodes.items():
        g.add_node(name, fn)
        g.add_edge(name, END)
    g.add_conditional_edges("understand", route, {n: n for n in nodes})
    return g.compile()


genie = build()

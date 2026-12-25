"""Several instructions in one message: "make it two, drop the rice and keep it under ₹600".

    split    the message into instructions, each read by the same grammar as a message of its own
    fold     limits into the order, and "make it two" into the dish it follows
    resolve  every "it" and "the rice" against the cart, before anything is changed

All of it is pure code. Nothing here touches the cart. The rule it exists to keep: each instruction ends up done, asked
about, or named in the reply as not done.
"""

import re
from typing import Any

from pydantic import BaseModel, Field

from ..catalog import matches, words
from .nlu import DISH_WORDS, STOP, Turn, parse, tidy

MOST = 6            # instructions acted on in one message
COMMANDS = {"add", "swap", "remove", "set_quantity", "change_restaurant", "keep", "clear_cart", "cancel_order", "track",
            "show_cart", "usual", "checkout"}
ORDERS = {"order", "browse", "add"}
BREAK = re.compile(r"\s*[;!?\n]+\s*|\s*\.(?:\s+|$)|\s*,\s*(?:(?:and|but|then|also|plus|aur|phir)\s+)*|"
                   r"\s+(?:(?:and|but|then|plus|phir|lekin|magar|while|(?<!\bek )aur|&|\+)\s+)+(?:(?:then|also)\s+)*|\s+also\s+")
LEAD = re.compile(r"(?:please |can you |could you |i want you to |i'?d (?:rather |also )?like to |also |then |now )+")
WANTS = re.compile(r"\b(?:get|give|bring|order|want|need|like|have|include|throw in|mangwa\w*|chahiye)\b")
VERB_LAST = re.compile(r"\b(?:hata(?:o| do| de| dena)?|nikal(?:o| do| de)?|add)$")


class Reading(BaseModel):
    turns: list[Turn]
    unknown: list[str] = Field(default_factory=list)   # words nobody understood, to be named in the reply
    clash: str | None = None                           # two instructions that cannot both hold


def _kind(piece: str, t: Turn) -> str:
    if t.intent in COMMANDS or t.spice_shift or t.goals and re.search(r"\b(?:make|turn|change)\b", piece):
        return "do"
    if t.intent in ("confirm", "deny"):
        return "filler"
    thing = bool(t.query and not t.unexplained or t.dishes or t.cuisine or t.unavailable or t.restaurant)
    if thing:
        return "do" if WANTS.search(piece) and t.intent == "order" else "thing"
    if t.has_request and not (t.query and t.unexplained) or t.own_budget or t.people or t.notes or t.occasion:
        return "rule"
    if t.unexplained or t.intent in ("override", "usual", "help"):
        return "other"
    return "do" if t.intent == "pick" else "filler"


def _same_list(before: str, link: str, piece: str) -> bool:
    """Does "the vada" in "remove the rice and the vada" go too? Not in "drop the rice, then maybe two dosas"."""
    if re.search(r"\b(?:then|phir|also|but)\b", link):
        return False
    fresh = r"\b(?:an?|\d+|some|maybe|perhaps|oh|ek)\b"
    return not re.search(fresh, piece) or bool(re.search(r"\b(?:an?|\d+|some|ek)\b", before)
                                               and not re.search(r"\b(?:maybe|perhaps|oh)\b", piece))


def split(text: str) -> list[tuple[str, Turn]]:
    """One (words, reading) per instruction. A phrase without a verb of its own continues the one before it."""
    t, at, pieces, link = tidy(text), 0, [], ""
    for m in [*BREAK.finditer(t), None]:
        if piece := t[at:m.start() if m else len(t)].strip():
            pieces.append((link, piece))
            link = ""
        link, at = (link + m[0], m.end()) if m else (link, at)
    out: list[tuple[str, Turn]] = []
    waiting: list[str] = []         # opening words that belong to whatever comes next
    for link, piece in pieces:
        bare = LEAD.sub("", piece) if LEAD.match(piece) else piece
        turn = parse(bare)
        kind, prev = _kind(bare, turn), out[-1] if out else None
        if kind == "filler":
            continue
        if kind == "do" and waiting and VERB_LAST.search(bare):      # "paneer aur rice hata do"
            verb = "remove" if turn.intent == "remove" else "add"
            out += [(w, parse(f"{verb} {w}")) for w in waiting]
            waiting = []
        if kind == "do" or kind == "other":
            out += [(w, parse(w)) for w in waiting]
            waiting = []
            out.append((bare, turn))
        elif not prev:
            waiting.append(bare)
        elif kind == "thing" and prev[1].intent in COMMANDS - {"add"} | {"unknown", "refine"}:
            verb = "remove" if prev[1].intent == "remove" and _same_list(prev[0], link, bare) else "keep" if prev[1].intent == "keep" else \
                "make" if parse(f"make {bare}").intent == "set_quantity" and prev[1].intent == "set_quantity" \
                and re.search(r"\w+ (?:to )?(?:\d+|one|two|three|four|five|six)$", bare) else "add"
            out.append((bare, parse(f"{verb} {bare}")))
        else:                                                         # "add a dosa" + "a vada" / "no peanuts"
            joined = f"{prev[0]} and {bare}" if kind == "thing" else f"{prev[0]}, {bare}"
            again = parse(joined)
            if again.intent == prev[1].intent:
                out[-1] = (joined, again)
            else:
                out.append((bare, turn))
    out += [(w, parse(w)) for w in waiting]
    # A lone verb followed by the same instruction with an object is a sentence started again: "lose... remove the rice".
    out = [p for p, after in zip(out, [*out[1:], None], strict=False) if not (
        after and " " not in p[0] and p[1].intent in COMMANDS and p[1].intent == after[1].intent and after[1].target)]
    return [(said, t.model_copy(update={"said": said})) for said, t in out]


def read(text: str) -> list[tuple[str, Turn]]:
    """The message as separate instructions, or as the one request it has always been read as."""
    whole = parse(text)
    if whole.intent in ("override", "confirm", "deny"):
        return [(text, whole)]
    parts = split(text)
    turns = [t for _, t in parts]
    at_odds = not CORRECTION.search(tidy(text)) and any(_clash(a, b) for n, a in enumerate(turns) for b in turns[n + 1:])
    if len(parts) < 2 or not at_odds and not any(t.intent in COMMANDS for t in turns):
        return [(text, whole)]
    return parts


# "under 500, no wait, under 300" is one person changing their mind, not a contradiction.
CORRECTION = re.compile(r"\b(?:actually|instead|rather|sorry|i mean|i meant|no wait|wait|make that|nahi)\b")
def leading(text: str) -> tuple[str, str]:
    """The first phrase of a message and the rest: ("yes", "make it two and add a vada")."""
    t = tidy(text)
    m = BREAK.search(t)
    return (re.sub(r"[^\w ]", "", t[:m.start()]).strip(), t[m.end():]) if m else (t, "")


LIMITS = ("max_total", "max_eta_minutes", "diet")
TASTE = ("min_spice", "max_spice", "prefer", "goals")
NOTHING: tuple[object, ...] = (None, [])


def _clash(a: Turn, b: Turn) -> str | None:
    for key, name in (("max_total", "budgets"), ("max_eta_minutes", "delivery times"), ("diet", "diets")):
        x, y = getattr(a, key), getattr(b, key)
        if x is not None and y is not None and x != y:
            shown = (f"₹{x:,}", f"₹{y:,}") if key == "max_total" else (str(x), str(y))
            return f"That gives me two {name}, {shown[0]} and {shown[1]}. Which one holds?"
    if a.spice_shift and b.spice_shift and a.spice_shift != b.spice_shift and a.target == b.target:
        return "You asked for both more and less spice. Which one?"
    return None


def _lend(to: Turn, limits: Turn) -> None:
    for key in LIMITS:
        if getattr(limits, key) is not None:
            setattr(to, key, getattr(limits, key))
    to.own_budget = to.own_budget or limits.own_budget
    to.exclude_allergens = sorted({*to.exclude_allergens, *limits.exclude_allergens})
    to.exclude_words = list(dict.fromkeys([*to.exclude_words, *limits.exclude_words]))[:5]
    to.exclude_cuisines = list(dict.fromkeys([*to.exclude_cuisines, *limits.exclude_cuisines]))
    to.occasion = to.occasion or limits.occasion
    to.notes = list(dict.fromkeys([*to.notes, *limits.notes]))
    to.said = f"{to.said}, {limits.said}"


def _is_rule(t: Turn) -> bool:
    return t.intent in ("refine", "order", "unknown", "browse") and not (
        t.query or t.dishes or t.cuisine or t.restaurant or t.spice_shift or t.delegated or t.feast or t.quantity
        or t.unavailable) and bool(t.has_request or t.own_budget or t.notes or t.occasion)


def _one_thing(t: Turn) -> bool:
    return t.intent in ORDERS and len(t.dishes) < 2 or t.intent == "swap"


def fold(parts: list[Turn]) -> Reading:
    """Limits join the instruction they qualify, and "it" joins the dish just named."""
    out: list[Turn] = []
    unknown: list[str] = []
    held: list[Turn] = []
    clash: str | None = None
    for i, a in enumerate(parts):
        for b in parts[i + 1:]:
            clash = clash or _clash(a, b)
    for t in (p.model_copy(deep=True) for p in parts):
        prev = out[-1] if out else None
        if t.intent == "keep" and not t.target or t.intent in ("checkout", "confirm", "help"):
            continue      # "keep my diet" always holds, and the changed order is previewed anyway
        if t.notes and t.notes[0].startswith("did_you_mean_") or t.intent == "override" or not (
                t.has_request or t.spice_shift or t.own_budget or t.notes or t.unavailable or t.intent in COMMANDS | {"pick"}
                or t.quantity or t.people):
            unknown.append(t.said)
        elif t.unexplained and not (t.query or t.dishes or t.cuisine or t.unavailable) and t.intent in ("add", "order"):
            unknown.append(t.said)
        elif t.intent == "order" and t.said and t.query and t.unexplained and not WANTS.search(t.said) and not any(
                w in DISH_WORDS for w in words(t.query)):
            unknown.append(t.said)      # "ring the doorbell" is not the name of a dish
        elif _is_rule(t):
            taste = {k: getattr(t, k) for k in TASTE if getattr(t, k) not in NOTHING}
            if taste and prev and _one_thing(prev):
                for k, v in taste.items():
                    setattr(prev, k, v)
            elif taste and not prev and any(p.intent in ORDERS for p in parts):
                held.append(t)
            elif taste:
                out.append(t.model_copy(update={"intent": "swap"}))
                continue
            if prev:
                _lend(prev, t)
            else:
                held.append(t)
        elif t.spice_shift and not t.query and t.intent != "swap":
            if prev and _one_thing(prev) and not t.target:
                prev.min_spice, prev.max_spice = t.min_spice, t.max_spice
                _lend(prev, t)
            else:
                out.append(t.model_copy(update={"intent": "swap"}))
        elif t.intent == "set_quantity" and prev and (home := _named_in(prev, t.target)) is not None:
            if home < 0:
                prev.quantity = t.quantity if t.quantity is not None else (prev.quantity or 1) + (t.quantity_shift or 0)
            else:
                w = prev.dishes[home]
                w.quantity = max(1, min(50, t.quantity if t.quantity is not None else w.quantity + (t.quantity_shift or 0)))
            _lend(prev, t)
        else:
            out.append(t)
    for t in held:
        if out:
            for k in TASTE:
                if getattr(t, k) not in NOTHING and _one_thing(out[0]):
                    setattr(out[0], k, getattr(t, k))
            _lend(out[0], t)
        else:
            out.append(t)
    return Reading(turns=out, unknown=unknown, clash=clash)


def _named_in(prev: Turn, target: str | None) -> int | None:
    """Does this quantity belong to the dish the previous instruction named? -1 for its only dish, else an index."""
    if prev.intent not in ORDERS | {"swap"}:
        return None
    hits = [i for i, w in enumerate(prev.dishes) if target and matches(target, w.query)]
    if len(hits) == 1:
        return hits[0]
    if not prev.dishes and (not target or prev.query and matches(target, prev.query)):
        return -1
    return None


# ---- against the cart -----------------------------------------------------------------------

class Op(BaseModel):
    kind: str                       # remove | quantity | swap | change_restaurant | add
    turn: Turn
    dish_id: str | None = None
    quantity: int | None = None


class Plan(BaseModel):
    ops: list[Op] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)     # instructions with nothing to do, said out loud
    question: str | None = None
    at: int | None = None                              # which instruction the question is about
    among: list[dict[str, str]] = Field(default_factory=list)


ORDER_OF_WORK = ("remove", "quantity", "swap", "change_restaurant", "add")


def _which(t: Turn, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if t.target:
        return [i for i in items if matches(t.target, i["name"])]
    if len(items) > 1 and t.spice_shift == "less":
        return [i for i in items if i["spice_level"]]
    return items


ADDING = re.compile(r"\b(?:add|include|order|want|need)\b")
EXCEPT = re.compile(r"\b(?:everything|all)\b.*?\b(?:except|besides|other than)\b(?: for)?\s*(.*)")


def _expand(turns: list[Turn], items: list[dict[str, Any]]) -> tuple[list[Turn], list[int]]:
    """ "Everything except the dosa" becomes one removal per other item. Each keeps the number of its instruction."""
    out: list[Turn] = []
    numbers: list[int] = []
    for n, t in enumerate(turns):
        spared = EXCEPT.search(t.target or "") if t.intent == "remove" else None
        kept = [w for w in words(spared[1]) if w in DISH_WORDS] if spared else []
        stay = [i for i in items if any(matches(w, i["name"]) for w in kept)]
        each = [t.model_copy(update={"target": i["name"]}) for i in items if i not in stay] if stay else [t]
        out += each
        numbers += [n] * len(each)
    return out, numbers


def resolve(turns: list[Turn], items: list[dict[str, Any]], answers: dict[int, str]) -> Plan:
    """Decide exactly what each instruction does to this cart, or what has to be asked first."""
    plan = Plan()
    per: dict[str, list[tuple[Turn, str, int | None]]] = {}
    turns, numbers = _expand(turns, items)
    # "Drop the rice and make it two": once the rice is gone, "it" can only be what is left.
    going = [_which(t, items) for t in turns if t.intent == "remove" and t.target and not t.quantity]
    gone = {hit[0]["dish_id"] for hit in going if len(hit) == 1}
    left = [i for i in items if i["dish_id"] not in gone]
    for n, t in zip(numbers, turns, strict=True):
        if _is_rule(t):
            continue            # already in the order's limits
        if t.intent == "change_restaurant":
            plan.ops.append(Op(kind="change_restaurant", turn=t))
            continue
        if t.intent in ORDERS:
            plan.ops.append(Op(kind="add", turn=t))
            continue
        found = [i for i in items if i["dish_id"] == answers.get(n)] or (
            left if gone and len(left) == 1 and not t.target and t.intent != "remove" else _which(t, items))
        known = bool(t.target) and all(w in DISH_WORDS for w in words(t.target))
        if t.intent == "set_quantity" and not found and t.target and (t.quantity_shift or 0) > 0:
            plan.ops.append(Op(kind="add", turn=t.model_copy(update={
                "intent": "add", "query": t.target, "quantity": t.quantity_shift})))   # "another vada", none so far
            continue
        if t.intent == "keep" and t.target and (ADDING.search(t.said) or not found) and any(
                a.intent in ORDERS and matches(t.target, w) for a in turns for w in
                filter(None, [a.query, *(x.query for x in a.dishes)])):
            plan.question = f"You asked me to add {t.target}, and also not to. Which should it be?"
            return plan
        if t.intent == "keep" and not found and ADDING.search(t.said):
            continue        # "don't add a vada", and nobody did
        if not items or not found and (known or t.intent == "keep"):
            plan.notes.append(f"There is no {t.target or 'dish'} in your cart to "
                              f"{ {'remove': 'remove', 'swap': 'swap', 'keep': 'keep'}.get(t.intent, 'change') }.")
            continue
        if len(found) != 1:
            if t.intent == "keep":
                continue
            choice = found or items
            names = " or ".join(filter(None, [", ".join(i["name"] for i in choice[:-1]), choice[-1]["name"]]))
            verb = {"remove": "remove", "swap": "swap"}.get(t.intent, "change the quantity of")
            plan.question = (f"I do not see {t.target} in your cart. " if t.target and not found else "") + (
                f"Which one should I {verb}: {names}?" if len(choice) > 1 else f"It has {names}. Is that the one?")
            plan.at, plan.among = n, [{"dish_id": i["dish_id"], "name": i["name"]} for i in choice]
            return plan
        item = found[0]
        qty = None
        if t.intent == "set_quantity":
            qty = t.quantity if t.quantity is not None else item["quantity"] + (t.quantity_shift or 0)
            qty = max(qty, 0)
        elif t.intent == "remove" and t.quantity and t.quantity < item["quantity"]:
            qty = item["quantity"] - t.quantity      # "remove one dosa" out of three
        kind = {"set_quantity": "quantity"}.get(t.intent, "quantity" if qty else t.intent)
        per.setdefault(item["dish_id"], []).append((t, "remove" if kind == "quantity" and qty == 0 else kind, qty))
    for dish_id, asked in per.items():
        name = next(i["name"] for i in items if i["dish_id"] == dish_id)
        kinds = {k for _, k, _ in asked}
        amounts = {q for _, k, q in asked if k == "quantity"}
        swaps = [t for t, k, _ in asked if k == "swap"]
        again = any(op.kind == "add" and op.turn.query and matches(op.turn.query, name) and op.turn.min_spice is None
                    and op.turn.max_spice is None for op in plan.ops)
        if "remove" in kinds and (len(kinds) > 1 or again):
            plan.question = f"You asked me to remove {name}, and also to {'add' if again else 'keep'} it. Which should it be?"
        elif "keep" in kinds and len(kinds) > 1:
            plan.question = f"You asked me to keep {name} as it is, and also to change it. Which should it be?"
        elif len(amounts) > 1:
            plan.question = f"Should {name} be {' or '.join(str(a) for a in sorted(amounts))}?"
        elif sum(bool(t.query or t.cuisine) for t in swaps) > 1:
            plan.question = f"You asked me to swap {name} for two different things. Which one?"
        if plan.question:
            return plan
        if "remove" in kinds:
            plan.ops.append(Op(kind="remove", turn=asked[0][0], dish_id=dish_id))
        elif amounts:
            plan.ops.append(Op(kind="quantity", turn=asked[0][0], dish_id=dish_id, quantity=amounts.pop()))
        if swaps:
            one = swaps[0].model_copy(deep=True)
            for t in swaps[1:]:
                for k in ("query", "cuisine", "min_spice", "max_spice", "spice_shift", "prefer", "goals", "occasion"):
                    setattr(one, k, getattr(one, k) if getattr(one, k) not in NOTHING else getattr(t, k))
            plan.ops.append(Op(kind="swap", turn=one, dish_id=dish_id))
    plan.ops.sort(key=lambda op: ORDER_OF_WORK.index(op.kind))
    return plan


def answer(text: str, among: list[dict[str, str]]) -> str | None:
    """Does this message only say which dish was meant? "the lemon rice", "remove the large one", "yes" to one choice."""
    t = parse(text)
    if t.intent == "confirm":
        return among[0]["dish_id"] if len(among) == 1 else None
    if t.intent == "pick" and t.option and t.option <= len(among):
        return among[t.option - 1]["dish_id"]
    if t.intent not in ("order", "browse", "unknown", "remove", "swap", "set_quantity") or len(split(text)) > 1 \
            or t.spice_shift or t.quantity or t.max_total:
        return None
    size = {"large", "regular", "special", "combo"}
    said = [w for w in words(tidy(text)) if w in DISH_WORDS or w in size or w not in STOP and w not in ("remove", "swap")]
    hits = [a for a in among if said and all(w in words(a["name"]) for w in said)]
    return hits[0]["dish_id"] if len(hits) == 1 else None


__all__ = ["MOST", "Op", "Plan", "Reading", "answer", "fold", "leading", "read", "resolve", "split"]

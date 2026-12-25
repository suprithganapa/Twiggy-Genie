"""Which kinds of dish suit which request: "a light lunch", "a high-protein dinner", "an evening snack".

The dataset has no nutrition fields and no meal types. This table is the project's own judgement about 46 kinds of dish
(names without their size), kept in one place so it can be read and corrected. It is never shown as a measurement: every
reply that relies on it says it is an estimate. A dish that is missing here has unknown suitability, and an unknown dish is
never offered to someone who asked for a kind of meal. It cannot admit a dish: diet, allergens and limits are separate rules.
"""

import re
from typing import Any, Literal, NamedTuple, get_args

Occasion = Literal["breakfast", "lunch", "dinner", "meal", "snack"]
Goal = Literal["high_protein", "light", "healthy", "filling"]
OCCASIONS: tuple[str, ...] = get_args(Occasion)
GOALS: tuple[str, ...] = get_args(Goal)


class Kind(NamedTuple):
    breakfast: int      # 2 typical, 1 acceptable, 0 no
    main: int           # lunch, dinner, "a meal"
    snack: int
    high_protein: int   # 3 the main thing about the dish, 2 a fair amount, 1 a little, 0 hardly any
    light: int
    healthy: int
    filling: int
    protein_from: str


#  breakfast main snack | protein light healthy filling | protein comes from
TABLE = """
Paneer Biryani              0 2 0  2 0 1 3  paneer
Egg Biryani                 0 2 0  2 0 1 3  egg
Veg Dum Biryani             0 2 0  1 0 1 3  -
Mutton Biryani              0 2 0  2 0 1 3  mutton
Hyderabadi Chicken Biryani  0 2 0  2 0 1 3  chicken
Veg Manchurian              0 1 2  1 0 0 1  -
Kung Pao Chicken            0 2 0  3 1 1 2  chicken
Chilli Paneer               0 2 2  3 0 1 2  paneer
Schezwan Fried Rice         0 2 0  1 0 0 3  -
Egg Fried Rice              0 2 0  2 0 0 3  egg
Veg Hakka Noodles           0 2 0  1 0 0 2  -
Rasmalai                    0 0 0  1 0 0 1  -
Fruit Custard               0 0 0  1 2 1 0  -
Peanut Chikki               0 0 1  1 0 1 1  -
Gulab Jamun                 0 0 0  0 0 0 1  -
Chocolate Brownie           0 0 0  0 0 0 1  -
Sprouts Chaat               1 1 2  2 3 3 1  sprouts
Paneer Tikka Salad          0 2 0  3 2 3 1  paneer
Millet Khichdi              1 2 0  2 2 3 2  lentils
Grilled Chicken Bowl        0 2 0  3 2 3 2  chicken
Quinoa Salad                1 2 0  2 3 3 1  quinoa
Jeera Rice                  0 1 0  0 1 1 1  -
Chole Bhature               1 2 0  2 0 0 3  chickpeas
Dal Makhani                 0 2 0  2 0 1 2  lentils
Aloo Paratha                2 2 0  1 0 0 3  -
Rogan Josh                  0 2 0  3 0 1 2  mutton
Butter Chicken              0 2 0  3 0 0 2  chicken
Paneer Butter Masala        0 2 0  3 0 0 2  paneer
Kadai Paneer                0 2 0  3 0 1 2  paneer
Veg Thali (Coastal)         0 2 0  2 0 2 3  lentils
Fish Fry                    0 1 1  3 1 2 1  fish
Crab Masala                 0 2 0  3 0 1 2  crab
Prawn Curry                 0 2 0  3 1 2 2  prawns
Mysore Masala Dosa          2 2 0  1 1 1 2  -
Chettinad Chicken           0 2 0  3 0 1 2  chicken
Rava Upma                   2 1 1  1 2 2 2  -
Idli Sambar                 2 1 1  1 3 2 1  lentils
Medu Vada                   2 0 2  1 0 0 1  -
Masala Dosa                 2 2 0  1 1 1 2  -
Lemon Rice                  1 2 0  0 1 1 2  -
Pav Bhaji                   0 1 2  1 0 0 2  -
Vada Pav                    1 0 2  1 0 0 1  -
Pani Puri                   0 0 2  0 1 0 0  -
Dabeli                      0 0 2  1 0 0 1  -
Bhel Puri                   0 0 2  1 2 1 0  -
Chicken Kathi Roll          0 1 2  2 0 1 2  chicken
"""

KINDS: dict[str, Kind] = {}
for _row in TABLE.strip().splitlines():
    _m = re.fullmatch(r"(.+?)\s+((?:\d\s+){7})(\S+)", _row)
    assert _m, _row
    KINDS[_m[1]] = Kind(*map(int, _m[2].split()), "" if _m[3] == "-" else _m[3])

NEED = {"high_protein": 3, "light": 2, "healthy": 2, "filling": 2}
FLOOR = {"high_protein": 2, "light": 1, "healthy": 1, "filling": 1}     # never relaxed below this, not even with a yes
SAY = {"high_protein": "high-protein", "light": "light", "healthy": "healthy", "filling": "filling"}
SOFTER = {"high_protein": "Accept moderate protein", "light": "Accept something a little heavier",
          "healthy": "Accept something less wholesome", "filling": "Accept a smaller dish"}
CAVEAT = "That is my estimate from the kind of dish; the menus list no nutrition figures."


def _base(name: str) -> str:
    return re.sub(r" \((Combo|Large|Regular|Special)\)$", "", name)


def grade(name: str, occasion: str) -> int:
    """How usual this dish is for the occasion: 2 typical, 1 acceptable, 0 not, or unknown."""
    kind = KINDS.get(_base(name))
    return getattr(kind, occasion if occasion in ("breakfast", "snack") else "main") if kind else 0


def level(name: str, goal: str) -> int:
    kind = KINDS.get(_base(name))
    return getattr(kind, goal) if kind else 0


def suits(name: str) -> list[str]:
    """Every occasion and goal this kind of dish answers. For the landing page's preview."""
    return [o for o in OCCASIONS if grade(name, o)] + [g for g in GOALS if level(name, g) >= NEED[g]]


def fit(name: str, occasion: str | None, goals: tuple[str, ...]) -> float:
    """0 to 1: how well a dish answers the request, among dishes that already pass."""
    parts = [level(name, g) / 3 for g in goals] + ([grade(name, occasion) / 2] if occasion else [])
    return sum(parts) / len(parts) if parts else 0.0


def tag(name: str, goals: list[str] | tuple[str, ...]) -> str | None:
    """A few words for a card, worded as a likelihood."""
    kind = KINDS.get(_base(name))
    if not kind or not goals:
        return None
    words = {"high_protein": ["", "Likely low in protein", "Likely moderate protein", "Likely high in protein"],
             "light": ["", "Middling", "Likely light", "Likely light"], "healthy": ["", "", "Wholesome kind of dish", "Wholesome kind of dish"],
             "filling": ["", "Small", "Filling kind of dish", "Filling kind of dish"]}
    return words[goals[0]][getattr(kind, goals[0])] or None


def why(meal: dict[str, Any], goals: list[str]) -> str:
    """The sentence that explains a goal in a reply. Always marked as an estimate."""
    kinds = [k for i in meal["items"] if (k := KINDS.get(_base(i["name"])))]
    if not goals or not kinds:
        return ""
    said = []
    for g in goals:
        low = min(getattr(k, g) for k in kinds)
        if g == "high_protein":
            sources = list(dict.fromkeys(k.protein_from for k in kinds if k.protein_from))
            said.append(f"likely {'high' if low >= 3 else 'moderate'} in protein" + (f" ({' and '.join(sources)})" if sources else ""))
        else:
            said.append({"light": "likely light" if low >= 2 else "only fairly light", "healthy": "a wholesome kind of dish"
                         if low >= 2 else "only fairly wholesome", "filling": "filling" if low >= 2 else "on the small side"}[g])
    text = " and ".join(said)
    return f"{text[0].upper()}{text[1:]}. {CAVEAT}"


def describe(occasion: str | None, goals: list[str] | tuple[str, ...]) -> str | None:
    """ "a light, high-protein lunch", or None when nothing of the kind was asked."""
    if not occasion and not goals:
        return None
    return "a " + " ".join(filter(None, [", ".join(SAY[g] for g in goals), occasion or "dish"]))

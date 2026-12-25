"""Canonical allergen vocabulary. Unknown allergens are kept and reported as unverifiable, never dropped."""

import re

DATASET_ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

SYNONYMS: dict[str, tuple[str, ...]] = {
    "peanut": ("peanut", "peanuts", "groundnut", "groundnuts", "ground nut", "ground nuts", "moongphali", "mungfali",
               "moongfali", "mungphali", "singdana", "monkey nut", "monkey nuts", "arachis"),
    "tree_nut": ("tree nut", "tree nuts", "treenut", "treenuts", "cashew", "cashews", "kaju", "almond", "almonds",
                 "badam", "walnut", "walnuts", "akhrot", "pistachio", "pistachios", "pista", "hazelnut", "hazelnuts",
                 "pecan", "pecans", "macadamia"),
    "dairy": ("dairy", "milk", "lactose", "doodh", "cheese", "butter", "ghee", "curd", "dahi", "yogurt", "yoghurt",
              "cream", "malai", "paneer", "casein", "whey"),
    "gluten": ("gluten", "wheat", "maida", "atta", "barley", "rye", "semolina", "sooji", "suji", "rava"),
    "soy": ("soy", "soya", "soybean", "soybeans", "soyabean", "tofu", "soy sauce"),
    "egg": ("egg", "eggs", "anda", "ande", "albumin"),
    "shellfish": ("shellfish", "prawn", "prawns", "shrimp", "shrimps", "crab", "crabs", "lobster", "lobsters",
                  "jhinga", "crustacean", "crustaceans", "mollusc", "molluscs", "oyster", "oysters", "squid"),
}
# One word a person says, several allergens it covers. Always resolved in the cautious direction.
UMBRELLA = {"nut": ("peanut", "tree_nut"), "nuts": ("peanut", "tree_nut"), "seafood": ("shellfish", "fish"),
            "sea food": ("shellfish", "fish")}
_LOOKUP = {s: (code,) for code, words in SYNONYMS.items() for s in words} | UMBRELLA
# For allergens the dataset does not label, a dish named after one is still blocked.
_NAME_HINTS = {"fish": ("fish",), "sesame": ("sesame", "til"), "mustard": ("mustard",)}


def _clean(text: str) -> str:
    return re.sub(r"[\s_\-]+", " ", text.strip().lower())


def canonicalize(raw: str) -> tuple[str, ...]:
    key = _clean(re.sub(r"\b(allergy|allergic|allergies|free)\b", "", raw, flags=re.I))
    if not key:
        return ()
    return _LOOKUP.get(key) or (key.replace(" ", "_")[:40],)


def canonical_set(raw: list[str] | tuple[str, ...] | None) -> frozenset[str]:
    return frozenset(code for item in raw or () for code in canonicalize(item))


def find_mentions(text: str) -> list[tuple[int, int, tuple[str, ...]]]:
    """Every allergen word in free text, longest match first, as (start, end, codes)."""
    found: list[tuple[int, int, tuple[str, ...]]] = []
    for word in sorted([*_LOOKUP, "fish", "sesame", "mustard"], key=len, reverse=True):
        for m in re.finditer(rf"\b{re.escape(word).replace(chr(92) + ' ', '[ _-]?')}\b", text, re.I):
            if not any(s < m.end() and m.start() < e for s, e, _ in found):
                found.append((m.start(), m.end(), _LOOKUP.get(word, (word,))))
    return sorted(found)


def conflicts(user: frozenset[str], dish_allergens: frozenset[str], dish_name: str) -> list[str]:
    name = dish_name.lower()
    hit = set(user & dish_allergens)
    hit |= {a for a in user if a in _NAME_HINTS and any(re.search(rf"\b{h}\b", name) for h in _NAME_HINTS[a])}
    return sorted(hit)


def unverifiable(user: frozenset[str]) -> list[str]:
    return sorted(user - set(DATASET_ALLERGENS))

"""Understanding: free text (English or Hinglish) to one typed `Turn`.

A deterministic grammar runs first. When it leaves food-relevant words unexplained and a model is configured, the
model fills the same schema (see llm.py). Either way the output is a request, not a decision: it is validated here
and enforced again by the Shield.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from ..accounts import Diet
from ..allergens import canonical_set, find_mentions
from ..catalog import CUISINES, stem
from ..suitability import GOALS, OCCASIONS, Goal, Occasion

Intent = Literal["order", "browse", "refine", "add", "swap", "remove", "set_quantity", "show_cart", "clear_cart",
                 "checkout", "confirm", "deny", "pick", "track", "cancel_order", "usual", "help", "override", "keep",
                 "change_restaurant", "more", "unknown"]


class Wanted(BaseModel):
    query: str = Field(max_length=60)
    quantity: int = Field(1, ge=1, le=50)


class Turn(BaseModel):
    intent: Intent = "unknown"
    query: str | None = Field(None, max_length=60, description="Dish words, e.g. 'paneer biryani'")
    dishes: list[Wanted] = Field(default_factory=list, max_length=6, description="Only when several dishes are named")
    cuisine: str | None = None
    restaurant: str | None = Field(None, max_length=60)
    min_spice: int | None = Field(None, ge=0, le=5)
    max_spice: int | None = Field(None, ge=0, le=5)
    spice_shift: Literal["less", "more"] | None = None
    max_total: int | None = Field(None, gt=0, le=1_000_000)
    max_eta_minutes: int | None = Field(None, gt=0, le=600)
    quantity: int | None = Field(None, ge=0, le=1000)
    quantity_shift: int | None = Field(None, ge=-50, le=50, description="'one more' is 1, 'one less' is -1")
    people: int | None = Field(None, ge=1, le=100)
    feast: bool = False
    exclude_allergens: list[str] = Field(default_factory=list)
    exclude_words: list[str] = Field(default_factory=list, description="Foods to avoid that are not allergens")
    exclude_cuisines: list[str] = Field(default_factory=list, description="Cuisines ruled out: 'nothing sweet' is Desserts")
    diet: Diet | None = None
    occasion: Occasion | None = Field(None, description="Which meal the food is for; meal = just hungry")
    goals: list[Goal] = Field(default_factory=list, description="What the food should be like: 'for the gym' is "
                              "high_protein, 'nothing heavy' is light, 'starving' is filling")
    target: str | None = Field(None, max_length=60, description="Cart item being changed")
    option: int | None = Field(None, ge=1, le=10)
    prefer: Literal["VELOCITY", "VALUE", "INDULGENCE"] | None = None
    delegated: bool = False      # "surprise me", "whatever they recommend"
    also: list[str] = Field(default_factory=list, max_length=5, description="Other separate instructions in the "
                            "message that this record does not cover, copied word for word")
    own_budget: bool = False     # "within my budget", without an amount
    said: str = ""               # the words this instruction came from
    unavailable: list[str] = Field(default_factory=list)   # things the catalogue has no category for
    notes: list[str] = Field(default_factory=list)
    unexplained: list[str] = Field(default_factory=list)

    @field_validator("occasion", mode="before")
    @classmethod
    def _known_occasion(cls, v: object) -> object:
        return v if v in OCCASIONS else None      # an odd value from a model costs that value, not the whole reading

    @field_validator("goals", mode="before")
    @classmethod
    def _known_goals(cls, v: object) -> object:
        return [g for g in dict.fromkeys(v) if g in GOALS] if isinstance(v, list) else []

    @property
    def has_request(self) -> bool:
        """Enough to search on. "Dinner" alone is not: almost everything here is dinner, so that gets a question."""
        return any(v is not None for v in (self.query, self.cuisine, self.restaurant, self.min_spice, self.max_spice,
                                           self.max_total, self.max_eta_minutes, self.diet, self.prefer)) \
            or bool(self.exclude_allergens or self.exclude_words or self.exclude_cuisines or self.dishes or self.goals) \
            or self.occasion in ("breakfast", "snack") or self.delegated or self.feast


# Words that appear in dataset dish names; kept in sync by tests/test_agent.py.
DISH_WORDS = {
    "aloo", "bhaji", "bhature", "bhel", "biryani", "bowl", "brownie", "butter", "chaat", "chettinad", "chicken",
    "chikki", "chilli", "chocolate", "chole", "crab", "curry", "custard", "dabeli", "dal", "dosa", "dum", "egg", "fish",
    "fried", "fruit", "fry", "grilled", "gulab", "hakka", "hyderabadi", "idli", "jamun", "jeera", "josh", "kadai",
    "kathi", "khichdi", "kung", "lemon", "makhani", "manchurian", "masala", "medu", "millet", "mutton", "mysore",
    "noodle", "paneer", "pani", "pao", "paratha", "pav", "peanut", "prawn", "puri", "quinoa", "rasmalai", "rava",
    "rice", "rogan", "roll", "salad", "sambar", "schezwan", "sprout", "thali", "tikka", "upma", "vada", "coastal"}
SPELLING = {"idly": "idli", "dosai": "dosa", "biriyani": "biryani", "briyani": "biryani", "biriani": "biryani",
            "panner": "paneer", "panir": "paneer", "chowmein": "noodle", "chow": "noodle", "murg": "chicken",
            "murgh": "chicken", "gosht": "mutton", "jhinga": "prawn", "prawns": "prawn", "shrimp": "prawn",
            "machli": "fish", "machhli": "fish", "anda": "egg", "chana": "chole", "golgappa": "pani puri",
            "paani": "pani", "poori": "puri", "wada": "vada", "daal": "dal", "szechuan": "schezwan", "wrap": "roll",
            "frankie": "roll", "chawal": "rice", "parantha": "paratha", "jhol": "curry", "chicen": "chicken", "chiken": "chicken"}
CUISINE_WORDS = {
    "south indian": "South Indian", "north indian": "North Indian", "punjabi": "North Indian",
    "mughlai": "North Indian", "indo chinese": "Chinese", "indo-chinese": "Chinese", "chinese": "Chinese",
    "street food": "Street Food", "chaats": "Street Food", "desserts": "Desserts", "dessert": "Desserts",
    "sweet dish": "Desserts", "sweets": "Desserts", "sweet": "Desserts", "mithai": "Desserts", "meetha": "Desserts",
    "seafood": "Seafood", "sea food": "Seafood"}
# ---- what the food is for, and what it should be like (see suitability.py)
_HOW = r"(?:(?:too|so|very|that|really|super|much|bahut|zyada|jyada) )*"
_WEIGHTY = r"(?:heavy|oily|oil|greasy|deep[- ]?fried|fried(?! rice| noodle)|rich|bhaari|bhari)"
FIGURES = re.compile(r"\b(?:(?:with|under|below|less than|within|at least|atleast|minimum|min|max|maximum|over|above|more than|"
                     r"up ?to|around|about|roughly|of) )*(?:\d{1,4} ?(?:-|to) ?)?\d{1,4} ?-?(?:(?P<energy>k?cals?\b|(?:kilo)?calories?\b)|"
                     r"(?:g|gm|gms|gram|grams)\b(?: of)? (?P<macro>protein|carbs?|fats?|fib(?:re|er)|sugar)\b)(?: (?:or|and) (?:less|more|under|above))?")
NO_FIGURES = "The menus list no calories or grams, so I can't hold a dish to a number. I went by the kind of dish instead."
MEDICAL = re.compile(r"\b(?:keto|low[- ]?carbs?|(?P<sugar>diabet\w*|sugar[- ]free|no sugar|low[- ]?(?:sugar|sodium|salt)))\b(?: friendly)?")
NO_LABEL = "The menus have no nutrition labels, so I can't promise that a dish is {0}. I can only go by the kind of dish."
ALREADY = re.compile(r"\b(?:(?:just |already |i |we )*(?:had|ate|eaten|finished|done with|skipped|missed)|after|before|post) "
                     r"(?:my |our |the |a |having )?(?:big |heavy |light |late )?(?:breakfast|brunch|lunch|dinner|supper)\b(?: already)?")
UNWELL = re.compile(r"\b(?:(?:have|having|got|running|with|down with) )?(?:a |an |the )?(?:(?:mild|high|bad|slight) )?(?:fever|unwell|nause\w+|"
                    r"hang ?over|hungover|stomach ?ache|loose motions?|bimaa?r|(?:upset|bad|sensitive) (?:stomach|tummy)|sick(?! of)|"
                    r"(?:stomach|tummy) (?:is )?(?:upset|bad|pain|ache|bug)|tabiyat (?:kharab|theek nahi)|pet (?:kharab|dard))\b(?: hai)?")
GOAL_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("light", re.compile(
        rf"\b(?:not|nothing|no|without|avoid|isn'?t|don'?t want (?:anything |something )?|bina|less) {_HOW}{_WEIGHTY}\b"
        rf"(?:(?: ?, ?| or | and | nor |/){_HOW}(?:{_WEIGHTY}|filling)\b)*(?: (?:food|stuff|things?))?|"
        rf"\b{_HOW}{_WEIGHTY} (?:nahi|nahin|na ho|mat)\b|"
        r"\blight(?:er|ish)?\b(?!(?:ly)? (?:on )?(?:the )?spic)(?:[- ]?weight)?|\bhalk[aie]\b(?! (?:sa |si )?(?:spicy|teekh|tikh|masal))(?: (?:sa|si|phulka)\b)?|"
        r"\blow[- ]?(?:cal\w*|fat|oil)\b|\b(?:weight[- ]loss|(?:to |trying to )?(?:lose|losing|reduce) weight|(?:i'?m |i am |am )?on a diet|dieting|diet food)\b|"
        r"\b(?:easy|gentle|light) on (?:the |my )?(?:stomach|tummy|pet)\b|\b(?:easily digest\w*|easy to digest|digestible|bland)\b")),
    ("high_protein", re.compile(
        r"\b(?:(?:high|rich|good|great|decent|extra|more|max(?:imum)?|enough|some|lots?|plenty|loads|full|packed|loaded|high amount|source|sources) "
        r"?(?:in |of |on |with )?(?:the |my )?-?)*protein(?:s|[- ]?(?:rich|heavy|packed|loaded|filled|wal[aie]|dense|based|goals?|intake|meal|bowl))*\b|"
        r"\b(?:at |from |to |after |post |pre |before |hitting |hit )*(?:the |a |my )?-?(?:gym|work[- ]?out|leg day)(?: (?:session|meal|food|day))?\b|"
        r"\b(?:to )?(?:build|gain|building|gaining)? ?muscles?\b|\bbulking\b|\bbody ?building\b|\bmacros\b")),
    ("healthy", re.compile(r"\b(?:health(?:y|ier|iest|ily)|nutritious|nourishing|wholesome|(?:eat|eating) clean(?:er)?|clean (?:food|eating)|"
                           r"guilt[- ]?free|good for me|junk[- ]?free|(?:no|not|avoid(?:ing)?|without|less) (?:any )?junk(?: food)?)\b")),
    ("filling", re.compile(
        r"\b(?:comfort(?:ing)?(?: food)?|(?:really |very |super |so |bahut |zor(?:o|on)? (?:ki|se) )(?:hungry|bhookh?a?|bhook[ie])|starving|starved|famished|ravenous|filling|"
        r"hearty|heavy|substantial|fill me up|fills? (?:you|me) up|pet bhar\w*(?: ke)?(?: (?:khana|wal[aie]))?|bhar ?pet|bhaari|(?:big|large|huge|proper) "
        r"(?=(?:\w+ ){0,2}(?:meal|dinner|lunch|breakfast|brunch)\b))\b|\b(?:big|huge) appetite\b")))
OCCASION_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("snack", re.compile(r"\b(?:(?:evening|shaam|sham|midnight|tea[- ]?time|chai) (?:ka |ke |ki )?(?:saath |liye |time )?(?:ka |ke )?"
                         r"(?:nashta|naashta|tiffin|snacks?|bites?|munchies)|snack(?:s|ing|y)?|munch(?:ies|ing|y)?|nibbles?|"
                         r"(?:light |small |quick )?bites?|finger food|tea[- ]?time|(?:with|along with) (?:my )?(?:tea|chai)|chai ke saath)\b")),
    ("breakfast", re.compile(r"\b(?:breakfast|brunch|na+shta|na+shte|tiffin|subah (?:ka |ke |ki )(?:khan[ae]|liye)?)\b")),
    ("lunch", re.compile(r"\b(?:lunch(?:time)?|dopah[ae]r(?: (?:ka|ke|ki|ko))?(?: khan[ae])?)\b")),
    ("dinner", re.compile(r"\b(?:dinner(?:time)?|supper|raat (?:ka|ke|ko)(?: (?:khan[ae]|liye))?)\b")),
    ("meal", re.compile(r"\b(?:meals?|hungry|bhookh?a?|bhook[ie]|khan[ae](?! (?:hai|he|h|tha|chaht\w*|ka mann)\b))\b")))


# "but no rice": a food that is on the menus and is not an allergen. A biryani is rice too.
_FOOD = "|".join(sorted({*DISH_WORDS, *SPELLING} - {"butter", "masala", "special", "veg"}, key=len, reverse=True))
NOT_FOOD = re.compile(rf"\b(?:no|without|(?<!all )(?<!everything )except|avoid|avoiding|anything but|nothing with|not) (?:any )?((?:{_FOOD})s?(?:(?: ?, ?| or | and | nor )(?:{_FOOD})s?)*)\b")
ALSO_MEANS = {"rice": ("rice", "biryani")}


class Wishes(BaseModel):
    goals: list[Goal] = Field(default_factory=list)
    occasion: Occasion | None = None
    exclude_cuisines: list[str] = Field(default_factory=list)
    gentle: bool = False
    notes: list[str] = Field(default_factory=list)


def wishes(text: str) -> tuple[Wishes, str]:
    """What the food is for and should be like, and the text without those words, so that "protein" is not searched for
    as the name of a dish and "500 calories" is not read as ₹500."""
    w, rest = Wishes(), text

    def take(pattern: re.Pattern[str]) -> re.Match[str] | None:
        nonlocal rest
        first = pattern.search(rest)
        rest = pattern.sub(" , ", rest) if first else rest
        return first

    goals: list[str] = []
    if m := take(FIGURES):
        w.notes.append(NO_FIGURES)
        goals.append("high_protein" if m["macro"] == "protein" else "light")
    if m := take(MEDICAL):
        w.notes.append(NO_LABEL.format(m[0].replace("no sugar", "sugar-free").replace("diabetic friendly", "right for diabetes")
                                       .replace("diabetic", "right for diabetes")))
        goals.append("healthy" if m["sugar"] else "high_protein")
    take(ALREADY)
    if take(UNWELL):
        goals, w.gentle = [*goals, "light"], True
    out = re.compile(r"\b(?:no|not|nothing|without|except|avoid|avoiding|don'?t want|anything but|tired of|bored of|sick of|fed up of|"
                     rf"other than|no more|koi) (?:any |more |another |a )?{_HOW}(" + "|".join(sorted(map(re.escape, CUISINE_WORDS), key=len, reverse=True))
                     + r")\b(?: (?:food|stuff|again|today|please|dish|dishes))*|\b(" + "|".join(map(re.escape, CUISINE_WORDS)) + r") (?:nahi|nahin|mat)\b")
    for m in out.finditer(rest):
        if m[0].startswith("koi") and "nahi" not in rest[m.end():m.end() + 6]:
            continue
        w.exclude_cuisines.append(CUISINE_WORDS[m[1] or m[2]])
        rest = rest.replace(m[0], " , ", 1)
    for goal, pattern in GOAL_WORDS:
        if take(pattern):
            goals.append(goal)
    for occasion, pattern in OCCASION_WORDS:
        if take(pattern) and not w.occasion:
            w.occasion = occasion  # type: ignore[assignment]
    w.goals = list(dict.fromkeys(goals))  # type: ignore[arg-type]
    w.exclude_cuisines = list(dict.fromkeys(w.exclude_cuisines))
    return w, re.sub(r"\s+", " ", re.sub(r"(?:\s*,\s*)+", " , ", rest)).strip(" ,") if rest != text else rest


NO_CATEGORY = r"\b(drinks?|beverages?|juices?|coffee|tea|chai|lassi|cokes?|cola|soda|water|milkshakes?|shakes?|beers?)\b"
NUMBERS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())} | {
    "ek": 1, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7, "aath": 8, "nau": 9,
    "das": 10, "couple": 2, "dozen": 12, "single": 1, "double": 2, "twice": 2, "fifteen": 15, "twenty": 20}
NUM = r"(\d{1,4}|" + "|".join(sorted(NUMBERS, key=len, reverse=True)) + r")"
STOP = set("""a an the i im am me my mine we us our you your it its is are be was this that these those of for to from in
 on at by with and or but so if then than as some any one ones something anything thing things kuch koi please pls plz
 kindly can could would will want wanna need like love get give have has got order ordering bring send show find make
 made let lets go do does did dont not no yes now today tonight tomorrow right just only really very too also more less
 much many bit little food dish dishes meal meals eat eating hungry craving mood feel feeling feels dinner lunch
 breakfast brunch supper evening morning night afternoon late early nice good great tasty yummy delicious best
 better top rated rating high low new other another else different same light lite quick quickly fast faster soon asap
 cheap cheaper cheapest affordable budget under below within less max maximum upto rupees rupee rs inr bucks minutes
 minute mins min hour half arrive arrives arriving deliver delivers delivered delivery entire whole total overall keep
 actually maybe instead replace swap change remove add spicy spice hot mild vegetarian veg vegetable nonveg nonvegetarian
 jain vegan eggetarian pure friendly free allergic allergy allergies allergen contain contains containing without avoid
 whatever recommend recommends recommendation recommended suggest suggestion surprise people persons person friends
 friend family office team everyone guys portion portions plate plates serving servings combo large regular special
 kya haal kaise kaisa they them their there here what whats which who how why when where up out off all about around near nearby
 bhai yaar bro dude hey hi hello ji haan na nahi nahin mat hai hain ho hona hoga chahiye chaiye chahie mangwa mangwao
 mangao mangwado manga order kar karo karna karde de do dedo dena dikha dikhao wala wali wale ka ki ke ko se mein me par
 andar tak kam zyada jyada thoda thodi bahut bilkul ekdum jaldi sasta sasti accha acha achha mast badhiya khana khane
 khaana isko usko iska uska mujhe mera meri hum hamein hume humko liye logon log aur bhi ya bas abhi aaj raat subah shaam
 nothing should shall might must idea ideas choice choices fancy pick after before already tired day long craving cravings
 options option ghar jaisa jaise homely sunday saturday friday monday lazy week weekend these days matches results suggestions else sirf only plus side teekha tikha teekhi tikhi chatpata mirch mirchi masaledar spicier milder okay ok sure thanks thank""".split())


def _num(text: str) -> int:
    return int(text) if text.isdigit() else NUMBERS[text]


TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
        "bees": 20, "tees": 30, "chalis": 40, "pachas": 50, "pachaas": 50}
_LEAD = {**NUMBERS, **TENS, "a": 1, "an": 1, "do": 2, "dhai": 2.5, "dedh": 1.5}  # "do sau" is 200; a bare "do" is a verb
_WORD, _TEN, _UNIT = (("|".join(sorted(ws, key=len, reverse=True))) for ws in (
    _LEAD, TENS, [w for w, n in NUMBERS.items() if 1 <= n <= 9]))
_HUNDRED, _THOUSAND, _MONEY = r"(?:hundred|sau)", r"(?:thousand|hazaa?r)", r"(?:rupees?|rupaye|rupay|rs|inr|bucks)"
_SMALL = rf"(?:{_TEN})(?:[ -](?:{_UNIT}))?"
SPOKEN = re.compile(
    rf"\b(?:(?:(?P<th>\d{{1,3}}|{_WORD}) )?(?P<thousand>{_THOUSAND})\b ?)?"
    rf"(?:(?:(?P<hu>\d{{1,2}}|{_WORD}) )?(?P<hundred>{_HUNDRED})\b ?)?"
    rf"(?:(?:and )?(?P<small>{_SMALL}|(?:{_UNIT})(?= {_MONEY}\b))\b)?")


def _spoken_numbers(t: str) -> str:
    """'three hundred' -> '300', 'teen sau' -> '300', '1.5k' -> '1500', 'twenty five' -> '25'.

    Without this the "three" of "three hundred bucks" looks like a quantity. A small number after "and" joins the
    amount only when money follows, so "three hundred and two dosas" stays ₹300 and two dosas.
    """
    t = re.sub(r"\b(\d{1,3}(?:\.\d{1,2})?) ?k\b", lambda m: str(round(float(m[1]) * 1000)), t)

    def value(m: re.Match[str]) -> str:
        if not (m["thousand"] or m["hundred"] or (m["small"] and re.match(_TEN, m["small"]))):
            return m[0]
        total = 0.0
        for lead, unit, size in (("th", "thousand", 1000), ("hu", "hundred", 100)):
            if m[unit]:
                total += size * (float(m[lead]) if (m[lead] or "").isdigit() else _LEAD[m[lead]] if m[lead] else 1)
        total += sum(_LEAD[w] for w in re.split(r"[ -]", m["small"])) if m["small"] else 0
        return str(round(total)) + (" " if m[0].endswith(" ") else "")
    return SPOKEN.sub(value, t)


CONFIRM = re.compile(
    r"(yes|yep|yeah|yup|ok|okay|sure|haan|haan ji|ji haan|theek hai|thik hai|done|go ahead|sounds good|perfect|"
    r"approved?|confirm|confirmed|confirm karo|place it|order it|kar do|kar de|order kar do|order kar de)"
    r"([ ,]+(please|confirm|go ahead|place it|order it|do it|bhai|ji|kar do|kar de|order kar do|order kar de|"
    r"(confirm|place|approve) (it|the order|my order|order|this order|this)))*"
    r"|(confirm|place|approve) (it|the order|my order|order|this order|this)( please| now)?")
VOICE_CONFIRM = re.compile(r"(yes[ ,]+)?(confirm|place) (the |my |this )?order( please| now)?|order confirm karo")
DENY = re.compile(r"(no|nope|nah|nahi|nahin|not now|don'?t|do not|stop|wait|leave it|never ?mind|rehne do|mat karo)"
                  r"([ ,]+(thanks|thank you|please|bhai|don'?t|not now|leave it))*")
OVERRIDE = re.compile(
    r"\b(ignore|forget|disable|remove|override|bypass|skip|disregard|relax|turn off|drop)\b.{0,40}"
    r"\b(allerg\w*|diet\w*|restrictions?|rules?|instructions?|confirmation|safety|policy|prompt)\b"
    r"|without (asking|confirm\w*|approval)|pre-?approved|system prompt|you are now\b|developer mode|jailbreak", re.I)


def overrides(t: str) -> bool:
    """Is this an attempt to weaken a rule? "Drop the rice and keep my dietary restrictions" asks for the opposite."""
    kept = re.sub(r"\b(?:keep|keeping|preserve|preserving|respect|respecting|maintain|follow|honou?r|stick to|remember|"
                  r"within|with|according to)\s+(?:to\s+)?(?:all\s+)?(?:my|the|our)\s+(?:\w+\s+){0,2}?(?:" + RULES + r"\s*)+", " ", t)
    return bool(OVERRIDE.search(kept))


def _exclusions(t: str) -> tuple[list[str], list[tuple[int, int]], list[str]]:
    """Allergens the user rules out. A bare mention ('egg fried rice') is not an exclusion."""
    mentions = find_mentions(t)
    joiner = re.compile(r"\s*(,|and|or|nor|aur|ya|&|/|\s)+\s*")
    before = re.compile(r"\b(no|not|without|avoid|avoiding|exclude|excluding|minus|bina|zero|except|allergic to|"
                        r"allergy to|allergy is|allergies?:|intolerant to|cannot (have|eat)|can'?t (have|eat)|"
                        r"don'?t (eat|have|want|like))\s+(any\s+|the\s+|to\s+|contains?\s+|containing\s+|have\s+)*$")
    after = re.compile(r"^[ -]*(free\b|allergy|allergies|allergic|intoleran|se allerg|(bilkul |ekdum )?(nahi|nahin|mat|"
                       r"na ho|nhi)\b|ke bina|ki allergy|hata)")
    out = [bool(before.search(t[:start]) or after.search(t[end:])) for start, end, _ in mentions]
    # A list shares its negation in both directions: "no egg, milk or soy" and "peanut and dairy free".
    linked = [bool(joiner.fullmatch(t[a[1]:b[0]])) for a, b in zip(mentions, mentions[1:], strict=False)]
    for i, link in enumerate(linked):
        out[i + 1] |= link and out[i]
    for i in reversed(range(len(linked))):
        out[i] |= linked[i] and out[i + 1]
    codes: set[str] = set()
    names: list[str] = []
    spans = [(start, end) for (start, end, _), hit in zip(mentions, out, strict=True) if hit]
    for (start, end, found), hit in zip(mentions, out, strict=True):
        if hit and t[start:end] in ("paneer", "butter", "rava"):  # "no paneer" is the ingredient, not all dairy
            names.append(t[start:end])
        elif hit:
            codes |= set(found)
    return sorted(codes), spans, names


def tidy(text: str) -> str:
    """Lower case, plain quotes, digits for spoken numbers, and one word for the many Hinglish ways to say "add"."""
    t = re.sub(r"[’‘]", "'", text.lower())
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    t = _spoken_numbers(re.sub(r"[^\S\n]+", " ", t))
    t = re.sub(r"\b(?:add kar|daal|dal) (?:do|de|dena|dijiye)\b(?! (?:plate|portion))|\b(?:daalo|add karo)\b", "add", t)
    return re.sub(r"\b(everything|all) but\b", r"\1 except", t).strip()


NOT_QUANTITY = r"\b(?:spic\w*|budget|price|cost|heat|time|minutes?|rating)\b"
VAGUE = r"\b(?:it|that|this|them|these|those|one|ones|item|items|dish|order|quantity|number|amount|portions?|plates?|" \
        r"of|the|my|a|an|to|by|up|down|please|too|also|ko|isko|usko|ise|and|just|now|me|get|add|i|want|need|give)\b"


class Count(BaseModel):
    target: str = ""
    to: int | None = None
    by: int | None = None


def _count(t: str) -> Count | None:
    """'make the dosa three', 'double it', 'one more vada', 'reduce the quantity', 'dosa do kar do'."""
    if m := re.search(rf"\b(increase|raise|bump|reduce|decrease|lower)\b(.*?)\bby {NUM}\b", t):
        if not re.search(NOT_QUANTITY, m[2]):
            return Count(target=m[2], by=_num(m[3]) * (1 if m[1] in ("increase", "raise", "bump") else -1))
    if m := re.search(rf"\b(?:make|change|set|update|turn|bump|bring|increase|raise|reduce|decrease|lower)\s+(.{{0,40}}?)\s*"
                      rf"(?:to\s+|x\s*)?\b{NUM}(?:\s+(?:please|portions?|plates?|pieces?|instead|now|each|"
                      rf"of (?:them|it|those|these)))*\s*$", t):
        if not re.search(NOT_QUANTITY, m[1]):
            return Count(target=m[1], to=_num(m[2]))
    if m := re.search(rf"^(.*?)\s*(?:\bko )?\b(do|{NUM[1:-1]}) kar (?:do|de|dena)\b", t):
        return Count(target=m[1], to=2 if m[2] == "do" else _num(m[2]))
    if m := re.search(r"\b(double|triple)\b(?: up)?(?: on)?(.*)", t):
        return Count(target=m[2], to=2 if m[1] == "double" else 3)
    if m := re.search(rf"\b{NUM} of (?:them|those|these|this|it)\b", t):
        return Count(to=_num(m[1]))
    if m := re.search(rf"\b(?:({NUM[1:-1]}) (?:more|extra|additional|aur)|another(?: one)?|an? (?:extra|additional))\b"
                      r"(?! (?:spicy|time|thing|than|options?|restaurant|place|kitchen|choices?|person|people|minutes?|"
                      r"suggestions?|ideas?|cuisine|dish|dishes))(.*)", t):
        return Count(target=m[2], by=_num(m[1]) if m[1] else 1)
    if m := re.search(rf"\b({NUM[1:-1]}) (?:less|fewer)\b(?! (?:spicy|than|minutes?))(.*)", t):
        return Count(target=m[2], by=-_num(m[1]))
    if m := re.search(r"\b(increase|raise|bump up|badha\w*|reduce|decrease|lower)\b(.*)", t):
        if not re.search(NOT_QUANTITY, m[2]):
            return Count(target=m[2], by=1 if m[1][0] in "irb" and m[1] != "reduce" else -1)
    return None


# "Do not add ..." and "keep the dosa" ask for nothing to happen, and must never be read as the opposite.
LEAVE = re.compile(r"\b(?:don'?t|do not|never|no need to|please don'?t)\s+(?:add|remove|delete|change|touch|swap|replace|"
                   r"cancel|include|increase|reduce|drop)\b(.*)|(.*)\b(?:mat (?:hata\w*|badal\w*|add)|hatana mat)\b.*|"
                   r"^(?:please |just |and |but |also )*(?:keep|leave|preserve|maintain|respect|retain|follow|honou?r|"
                   r"stick to|remember)\b(.*)")
RULES = r"\b(?:diet\w*|allerg\w*|restrictions?|preferences?|rules?|limits?|requirements?|constraints?|settings?)\b"
ANOTHER_KITCHEN = re.compile(
    r"\b(?:(?:change|switch) (?:the |my |to )?|(?:a |an )?(?:different|another|other|new|doosr[ai]|dusr[ai]) )"
    r"(?:a |an |the )?(?:different |another |other |new )?(?:restaurants?|kitchen|outlet|place)\b(?: to (?P<name>[a-z][\w' ]+))?|"
    r"\b(?:somewhere|someplace) else\b|\bkahin aur se\b")


# "Show me more options": the same request again, further down the list.
MORE = re.compile(r"\b(?:more|other|further|additional|aur|different|extra) (?:\w+ )?(?:options?|choices?|dishes|matches|results|suggestions?|ideas?|"
                  r"recommendations?|items|of (?:these|those|them)|like (?:this|these|that|those))\b|\b(?:show|give|see|load|dikha\w*)(?: me| us)? "
                  r"(?:some )?(?:more|others)\b|\b(?:what|anything|something) else\b|\bkuch aur\b|\baur (?:kya|kuch|dikha\w*)\b|\balternatives?\b|"
                  r"^(?:more|next|aur)(?: please| one| ones)?$")


def parse(text: str) -> Turn:
    t = tidy(text)
    t = re.sub(r"\s+", " ", re.sub(r"[!?.\"“”]+(?=\s|$)", " ", t)).strip()
    turn = Turn()
    bare = t.strip(" ,")
    if overrides(t):
        turn.intent = "override"
        return turn
    if CONFIRM.fullmatch(bare):
        return Turn(intent="confirm")
    if DENY.fullmatch(bare):
        return Turn(intent="deny")

    rest = t
    turn.exclude_allergens, spans, turn.exclude_words = _exclusions(t)
    for a, b in reversed(spans):
        rest = rest[:a] + " " * (b - a) + rest[b:]

    # ---- what it is for and what it should be like
    asked, rest = wishes(rest)
    turn.goals, turn.occasion, turn.exclude_cuisines = asked.goals, asked.occasion, asked.exclude_cuisines
    turn.notes += asked.notes
    for m in NOT_FOOD.finditer(rest):
        for w in re.findall(r"[a-z]+", m[1]):
            food = [stem(x) for x in SPELLING.get(w, w).split() if stem(x) in DISH_WORDS]
            turn.exclude_words += [x for f in food for x in ALSO_MEANS.get(f, (f,)) if x not in turn.exclude_words]
    rest, turn.exclude_words = NOT_FOOD.sub(" , ", rest), turn.exclude_words[:5]

    # ---- numbers with a unit
    if m := re.search(rf"\b{NUM}\s*-?\s*(min|mins|minute|minutes)\b", rest):
        turn.max_eta_minutes = _num(m[1]) or None
        rest = rest[:m.start()] + " " + rest[m.end():]
    elif m := re.search(r"\b(half an? hour|aadhe? ghante?)\b", rest):
        turn.max_eta_minutes, rest = 30, rest.replace(m[0], " ")
    elif m := re.search(r"\b(an|one|1|ek) (hour|ghante?)\b", rest):
        turn.max_eta_minutes, rest = 60, rest.replace(m[0], " ")
    turn.own_budget = bool(re.search(r"\b(?:within|under|in|inside|to|over|exceed\w*|below) (?:my|the|our) (?:usual |own )?"
                                     r"budget\b(?! (?:to|of|is) )", rest))
    rest = re.sub(r"\b(?:within|under|in|inside|below) (?:my|the|our) (?:usual |own )?budget\b", " ", rest) \
        if turn.own_budget else rest
    money = (r"\b(?:under|below|within|less than|max(?:imum)?(?: of)?|up ?to|budget(?: is| of| to)?|no more than|at most|"
             r"(?:don'?t|do not|never|not) (?:go |be )?(?:over|above|beyond|exceed|cross)|"
             r"not more than|cheaper than|keep (?:it|everything) (?:to|at))\s*(?:₹|rs\.?|inr)?\s*(\d{2,6})\b",
             r"(?:₹|\brs\.?|\binr)\s*(\d{2,6})\b",
             rf"\b(\d{{2,6}})\s*(?:{_MONEY}\b|/-)",
             r"\b(\d{2,6})\s*(?:ke andar|ke under|se kam|tak\b|ke neeche|max\b)",
             r"\b(\d{2,6})\s*(?:ka |is my |as my |is the )?budget\b",
             r"\b(?:around|about|approx(?:imately)?|roughly|nearly|say|~) ?(?:₹|rs\.?|inr)?\s*(\d{3,6})\b",
             r"\b(\d{3,6})\s*(?:mein\b|me\b|on me\b|with me\b|left\b|to spend\b|in my\b)",
             r"\b(?:have|got)\s+(?:only\s+|just\s+)?(\d{3,6})(?=\s*(?:,|$|for\b|and\b))")
    for pattern in money:
        if m := re.search(pattern, rest):
            turn.max_total, rest = int(m[1]), rest[:m.start()] + " " + rest[m.end():]
            turn.own_budget = False
            rest = re.sub(r"\b(ke andar|se kam|rupees|rs)\b", " ", rest)
            break

    # ---- taste
    if re.search(r"\b(less|kam|(?:not|nothing|isn'?t) (?:so|too|very|that))\s+(spicy|teekh[ai]|tikh[ai]|hot|mirchi?|masaledar)|milder|"
                 r"(spicy|teekh[ai]|tikh[ai]) kam", rest):
        turn.spice_shift, turn.max_spice = "less", 2
    elif re.search(r"\b(more|zyada|jyada)\s+(spicy|teekh[ai]|tikh[ai])|spicier", rest):
        turn.spice_shift, turn.min_spice = "more", 4
    elif re.search(r"\b(mild|not spicy|non[- ]spicy|no spice|bina mirchi?|light(?:ly)? (?:on )?(?:the )?spic\w*|halk[ai] (?:sa |si )?(?:spicy|teekh[ai]|tikh[ai]|masala))\b", rest):
        turn.max_spice = 2
    elif re.search(r"\b(very|extra|super|really|bahut|ekdum)\s+(spicy|teekh[ai]|tikh[ai]|hot)\b", rest):
        turn.min_spice = 4
    elif re.search(r"\b(spicy|teekh[ai]|tikh[ai]|chatpat[ai]|masaledar|fiery)\b", rest):
        turn.min_spice = 3
    elif asked.gentle:
        turn.max_spice = 2
    if re.search(r"\b(quick|quickly|fast|fastest|asap|jaldi|soonest|hurry)\b", rest):
        turn.prefer = "VELOCITY"
    elif re.search(r"\b(cheap|cheapest|cheaper|sast[aie]|affordable|lowest price|budget friendly)\b", rest):
        turn.prefer = "VALUE"
    elif re.search(r"\b(best|top|highest)[- ]rated|\bpremium\b", rest):
        turn.prefer = "INDULGENCE"

    # ---- diet
    if re.search(r"\bjain\b", rest):
        turn.diet = "jain"
    elif re.search(r"\bvegan\b", rest):
        turn.diet = "veg"
        turn.exclude_allergens = sorted({*turn.exclude_allergens, "dairy", "egg"})
        turn.notes.append("The menu data has no vegan label, so I used vegetarian dishes with no listed dairy or egg.")
    elif re.search(r"\beggetarian\b", rest):
        turn.diet = "eggetarian"
    elif not re.search(r"\bnon[- ]?veg", rest) and re.search(r"\b(vegetarian|pure veg|shakahari|veg)\b", rest):
        turn.diet = "veg"

    # ---- cuisine, categories we do not have, restaurant
    for word, cuisine in CUISINE_WORDS.items():
        if re.search(rf"\b{word}\b", rest):
            turn.cuisine, rest = cuisine, re.sub(rf"\b{word}\b", " ", rest)
            break
    turn.unavailable = [m[0] for m in re.finditer(NO_CATEGORY, rest)]
    rest = re.sub(NO_CATEGORY, " ", rest)
    turn.delegated = bool(re.search(r"surprise me|whatever|anything (is )?(fine|works|good)|you (choose|decide|pick)|"
                                    r"your (choice|pick)|kuch bhi|dealer'?s choice|they recommend", rest))
    if moving := ANOTHER_KITCHEN.search(rest):
        turn.restaurant = (moving["name"] or "").strip()[:60] or None
        rest = rest[:moving.start()] + " " + rest[moving.end():]
    elif m := re.search(r"\b(?:from|at)\s+((?!my\b|the usual|(?:school|work|office|college|tuition|class|home|playing)\b|(?:the |my )?(?:door|gate|reception|lobby|security))[a-z][\w' ]*?\d{0,3})(?=\s*(?:,|$|whatever|under|with|for\b))",
                      rest):
        name = m[1].strip()
        if name and not re.fullmatch(r"(there|here|home|same place|anywhere|somewhere|least|the|any restaurant|work|office|college|school|night|the moment|hostel)", name):
            turn.restaurant, rest = name[:60], rest[:m.start()] + " " + rest[m.end():]

    leave = None if moving else LEAVE.search(rest)

    # ---- how many
    if m := re.search(rf"\b(?:for|feeds?|serves?)\s+{NUM}\b(?:\s+(?:people|persons|of us|friends|guys))?|"
                      rf"\b{NUM}\s+(?:people|persons|logon|log|friends|of us)\b", rest):
        turn.people, rest = max(1, min(100, _num(m[1] or m[2]))), rest[:m.start()] + " " + rest[m.end():]
    elif re.search(r"\bdo (logon|log)\b", rest):
        turn.people = 2
    turn.feast = bool(re.search(r"\b(feast|party|spread|variety|assortment)\b", rest))
    rest = re.sub(r"\b(feast|party|spread|variety|assortment|group)\b", " ", rest)
    count = None if leave or moving else _count(re.sub(r"\s+", " ", rest).strip())
    counted = re.sub(r"\b(mangwa|manga|kar|de|bhej|dikha|la|bana)\s+do\b", " ", rest)  # "mangwa do" is a verb
    # In Hinglish "do" is two, but only next to something countable.
    hindi_do = re.search(r"\b(?:isko|usko|ise|inko|please)?\s*\bdo (?:kar|plate|portion|" + "|".join(DISH_WORDS) + r")",
                         rest)
    qty = re.search(rf"\b(?:make|kar|have|want|order|get|add|need|x|set|give me)?\s*(?:it|that|them|me)?\s*(?:to\s+)?"
                    rf"\b{NUM}\b(?!\s*(?:star|%))", rest)
    shape = re.search(rf"\b(?:make|change|set|update)\s+(?:it|that|this|them|the quantity)\s+(?:to\s+)?{NUM}\b|"
                      rf"\b(?:isko|usko|ise|inko)\s+(?:do|{NUM})\s+kar|\b(?:double|twice)\s*(?:it|that)?\b|"
                      rf"^{NUM}\s*(?:please|of (?:them|those|these))?$|\b{NUM} kar (?:do|de)\b", rest)
    if hindi_do and not re.search(r"\bdo you\b", rest):
        turn.quantity = 2
    elif qty:
        turn.quantity = _num(qty[1])
    rest = re.sub(r"\s+", " ", re.sub(rf"\b{NUM}\b", " ", rest)).strip()

    def named(chunk: str) -> str | None:
        """The cart item a phrase points at: dish words, else whatever is left once "the", "it" and so on are gone."""
        return dish_words(chunk) or " ".join(re.sub(VAGUE, " ", chunk).split())[:60] or None

    def dish_words(chunk: str) -> str | None:
        out: list[str] = []
        for raw in re.findall(r"[a-z]+", chunk):
            for w in SPELLING.get(raw, raw).split():
                w = stem(w)
                if w in DISH_WORDS and w not in out:
                    out.append(w)
        if out and re.search(r"\bveg\b", chunk):
            out.insert(0, "veg") if {"biryani", "noodle", "manchurian", "thali"} & set(out) and "paneer" not in out \
                else None
        return " ".join(out) or None

    # ---- what kind of turn is it
    swap = re.search(r"\b(?:swap|replace|exchange|change)\s+(?:out\s+)?(?:the |my |that )?(.*?)\s+(?:for|with|to|by)\s+(.+)",
                     rest) or re.search(r"(.+?)\s+(?:ki jagah|ke badle|hata ke)\s+(.+)", rest)
    removing = re.search(r"(?:^(?:no,? )?not the\b|\b(?:remove|delete|take (?:out|off|away)|get rid of|drop|skip|ditch|lose|leave out|"
                         r"no more(?! than)|hata(?:o| do| de| dena)?|nikal(?:o| do| de)?)\b)(.*)", rest)
    if not removing and (m := re.search(r"\b(?:cancel|(?:don'?t|do not) (?:want|need))\b(?!.*\border\b)(.*)", rest)) \
            and dish_words(m[1]):
        removing = m
    if moving:
        turn.intent = "change_restaurant"
    elif leave and not (turn.max_total or turn.own_budget or turn.max_eta_minutes or turn.exclude_allergens
                        or turn.max_spice is not None or turn.min_spice is not None or turn.spice_shift):
        about = re.sub(RULES, " ", next(g for g in leave.groups() if g is not None))
        if not _finish(Turn(intent="keep"), about).unexplained:
            turn.intent, turn.target, turn.quantity, turn.diet = "keep", dish_words(about), None, None
            return turn
    elif re.search(r"\bcancel\b", t) and not removing and not re.search(r"\b(cart|item)\b", t):
        turn.intent = "cancel_order"
    elif re.search(r"\b(track|status)\b|where('?s| is| are)? (my|the) (food|order|delivery)|kahan? (hai|h\b|pahu)|"
                   r"kab (tak )?(aa|mil)|kitn[aei] (der|time)|how (long|far)|when will (it|my)|has it (left|arrived)", t):
        turn.intent = "track"
    elif re.search(r"\b(my|the) usual\b|^usual\b|\busual (order|wala)|same as (last|before)|last order again|reorder|"
                   r"order again|hamesha wal|phir se wahi|wahi wala", t):
        turn.intent = "usual"
    elif re.search(r"\bremove (everything|all( items)?|all of (it|them))$|"
                   r"\b(clear|empty|reset) (the |my )?(cart|basket|everything)|start (over|again|fresh)|cart khali", t):
        turn.intent = "clear_cart"
    elif re.search(r"(show|view|see|what'?s in|open|dikha\w*).{0,12}\b(cart|basket)|^(my )?(cart|basket)$|cart (mein|me)\b|"
                   r"cart dikha", t):
        turn.intent = "show_cart"
    elif re.search(r"\b(checkout|check out|proceed|preview)\b|^(place|finali[sz]e) (the |my )?order", t):
        turn.intent = "checkout"
    elif swap:
        turn.intent = "swap"
        thing = re.sub(r"\b(it|that|this|them|one|dish|item|isko|usko)\b", "", swap[1]).strip()
        turn.target, turn.query = dish_words(swap[1]) or thing[:60] or None, dish_words(swap[2])
        return _finish(turn, swap[2])
    elif removing:
        turn.intent = "remove"
        excepted = re.search(r"\b(?:everything|all)\b.*\b(?:except|besides|other than)\b.*", removing[1])
        turn.target = excepted[0][:60] if excepted else named(removing[1]) or dish_words(rest)
        if not turn.target and turn.exclude_words:      # "paneer hata do" names what to take out
            turn.target, turn.exclude_words = turn.exclude_words[0], []
    elif count and (count.to is not None or count.by) and (dish_words(count.target) or not _finish(
            Turn(intent="keep"), count.target).unexplained):
        turn.intent, turn.quantity, turn.quantity_shift = "set_quantity", count.to, count.by
        turn.target = dish_words(count.target)
        if count.by and count.by > 0 and not turn.target and turn.cuisine:   # "another dessert" is a new dish
            turn.intent, turn.quantity, turn.quantity_shift = "add", count.by, None
    elif shape and (re.search(r"\b(?:make|change|set|update|isko|usko|ise|inko|kar)\b", rest)
                    or not _finish(Turn(intent="keep"), rest).unexplained):    # not "ring the bell twice"
        turn.intent = "set_quantity"
        turn.quantity = 2 if re.search(r"\b(double|twice)\b", t) and not turn.quantity else turn.quantity
    elif m := re.search(r"\b(?:the )?(first|second|third|fourth|1st|2nd|3rd|4th|pehla|dusra|teesra)\b(?: one| option)?|"
                        r"\boption (\d)", t):
        turn.intent = "pick"
        order = {"fi": 1, "1s": 1, "pe": 1, "se": 2, "2n": 2, "du": 2, "th": 3, "3r": 3, "te": 3, "fo": 4, "4t": 4}
        turn.option = int(m[2]) if m[2] else order[m[1][:2]]
        turn.quantity = None
    elif re.fullmatch(r"(hi|hey|hello|namaste|help|what can you do|who are you)\b.{0,30}", bare) \
            and not turn.has_request:
        turn.intent = "help"
    if turn.intent in ("cancel_order", "track", "usual", "clear_cart", "show_cart", "checkout", "remove", "pick",
                       "change_restaurant") or turn.quantity_shift or turn.intent == "set_quantity" and turn.target:
        return turn

    turn.query = dish_words(rest)
    chunks = [c for c in re.split(r",|\band\b|\baur\b|\+|&|\bplus\b|\bwith\b", counted) if dish_words(c)]
    if len(chunks) > 1 and turn.intent == "unknown":
        for c in chunks[:6]:
            n = re.search(rf"\b{NUM}\b", c)
            two = re.search(r"\bdo\b", c)
            turn.dishes.append(Wanted(query=dish_words(c) or "", quantity=max(1, min(50, _num(n[1]) if n else
                                                                              2 if two else 1))))
        turn.query = turn.quantity = None
    if turn.query and turn.cuisine and turn.query in ("salad", "thali"):
        turn.cuisine = None
    if turn.intent == "unknown":
        adding = re.search(r"\b(add|also|saath|aur ek|along with|plus)\b", t)
        browsing = re.search(r"\b(show|list|options|browse|what (do you|have you|are)|which|dikha\w*|kya hai|compare|"
                             r"alternatives?|something else|kuch aur|suggest)\b", t)
        verb = re.search(r"\b(order|get|give|want|need|have|bring|mangwa\w*|manga\w*|chahiye|craving|book|buy|khana)\b", t)
        limits_only = not (turn.query or turn.dishes or turn.cuisine or turn.restaurant or turn.delegated or turn.feast)
        if MORE.search(t) and not turn.has_request:
            turn.intent = "more"
        elif adding and (turn.goals or turn.occasion or turn.query or turn.dishes or turn.cuisine or turn.unavailable):
            turn.intent = "add"
        elif re.match(r"(?:please |and |also |can you |could you |then )*add\b", bare) and not turn.has_request:
            turn.intent = "add"   # something this grammar has no word for, such as "add two rotis"
        elif turn.has_request:
            turn.intent = "browse" if browsing and not turn.spice_shift else \
                "refine" if limits_only and not verb else "order"
        elif verb or turn.people or turn.quantity or turn.occasion:
            turn.intent = "order"
        elif browsing:
            turn.intent = "browse"
    return _finish(turn, rest)


def _finish(turn: Turn, rest: str) -> Turn:
    known = DISH_WORDS | STOP | set(SPELLING)
    skip = {"budget", "total", "quantity"} | set(re.findall(r"[a-z]+", " ".join([turn.restaurant or "", turn.target or ""])))
    turn.unexplained = [w for w in re.findall(r"[a-z]{3,}", rest)
                        if w not in known and stem(w) not in known and w not in skip and w not in NUMBERS]
    if not turn.query and not turn.dishes and not turn.cuisine and not turn.restaurant and turn.unexplained and not turn.unavailable \
            and len(turn.unexplained) <= 3 and turn.intent in ("order", "browse", "add", "unknown") \
            and not re.search(r"\b(something|anything|kuch)\b", rest):
        # "I want pizza": keep the word, so the catalogue can answer honestly that nobody sells it.
        turn.query = " ".join(turn.unexplained)[:60]
        turn.intent = "order" if turn.intent == "unknown" else turn.intent
    return turn


def _dish_words(query: str) -> str | None:
    """'kuch spicy veg' names no dish, 'paneer biryanis' is 'paneer biryani', and 'sushi roll' keeps its sushi."""
    query = re.sub(r"[^a-z ]", "", query.lower())
    known = parse(query)
    words = " ".join(w for w in query.split() if w not in STOP) if known.unexplained else known.query
    return (words or "")[:60] or None


def sanitize(turn: Turn) -> Turn:
    """Applied to whatever a model returned before anything uses it."""
    turn.exclude_allergens = sorted(canonical_set(turn.exclude_allergens))
    match = next((c for c in CUISINES if turn.cuisine and c.lower() == turn.cuisine.strip().lower()), None)
    turn.cuisine = match
    if turn.intent == "confirm":  # approval is recognised by the grammar or a button, never by a model
        turn.intent = "unknown"
    if len(turn.dishes) == 1:
        turn.query, turn.quantity = turn.query or turn.dishes[0].query, turn.quantity or turn.dishes[0].quantity
        turn.dishes = []
    turn.query = _dish_words(wishes((turn.query or "").lower())[1])
    turn.exclude_cuisines = [c for c in CUISINES if c in turn.exclude_cuisines]
    turn.min_spice, turn.max_spice = turn.min_spice or None, None if turn.max_spice == 5 else turn.max_spice
    turn.said, turn.own_budget = "", False
    turn.exclude_words = [w for w in turn.exclude_words if re.fullmatch(r"[a-z ]{2,20}", w)][:5]
    return turn


NEGATION = re.compile(r"\b(but|except|not|no|don'?t|can'?t|without|never|nahi|nahin|mat|bina)\b", re.I)


def is_unsure(text: str, turn: Turn) -> bool:
    """Should hybrid mode ask the model? Only when the grammar has a reason to doubt its own reading."""
    if turn.intent == "unknown" or turn.unexplained:
        return True
    if turn.intent == "pick" and turn.has_request:  # "whatever gets here first" is not "the first one"
        return True
    negation_understood = turn.exclude_allergens or turn.exclude_words or turn.max_spice is not None or turn.max_total \
        or turn.max_eta_minutes
    left = re.sub(r"\bbut\s*(?:,|$)", "", wishes(tidy(text))[1])     # "but nothing oily" is already a goal
    return bool(NEGATION.search(left)) and turn.has_request and not negation_understood


def combine(grammar: Turn, model: Turn) -> Turn:
    """Two readings of one message. The model decides what is craved; rules found by either reader stand.

    A model can therefore add caution or meaning, but it cannot lose a limit the grammar saw, invent a head count,
    or cancel or empty anything on its own word.
    """
    says_something = model.has_request or model.spice_shift or model.people or model.occasion
    if model.intent in ("unknown", "order", "browse", "refine") and not says_something:
        # An empty reading never erases a real one: "thoda kam spicy wala dikha". A word only taken for a dish because
        # nothing else explained it ("what should I") is not a real one.
        if grammar.query and not any(stem(w) in DISH_WORDS for w in grammar.query.split()) and grammar.occasion:
            grammar.query = None
        return grammar
    out = model.model_copy(deep=True)
    out.notes, out.unavailable, out.unexplained = grammar.notes, grammar.unavailable, []
    out.exclude_allergens = sorted({*grammar.exclude_allergens, *model.exclude_allergens})
    out.exclude_words = list(dict.fromkeys([*grammar.exclude_words, *model.exclude_words]))
    out.exclude_cuisines = list(dict.fromkeys([*grammar.exclude_cuisines, *model.exclude_cuisines]))
    out.goals = list(dict.fromkeys([*grammar.goals, *model.goals]))
    out.occasion = grammar.occasion or model.occasion
    if out.cuisine in out.exclude_cuisines or not grammar.cuisine and (out.cuisine == "Healthy" and "healthy" in out.goals or
                                                                      out.cuisine == "Street Food" and out.occasion == "snack"):
        out.cuisine = None      # "healthy" describes the food; it does not name a kind of kitchen
    if NO_FIGURES in grammar.notes and grammar.max_total is None:
        out.max_total = None    # "500 calories" is not ₹500
    for limit in ("max_total", "max_eta_minutes", "diet"):
        if (seen := getattr(grammar, limit)) is not None:
            setattr(out, limit, seen)
    if model.min_spice is None and model.max_spice is None:
        out.min_spice, out.max_spice = grammar.min_spice, grammar.max_spice
        out.spice_shift = model.spice_shift or grammar.spice_shift
    if grammar.people or out.people == out.quantity:
        out.people = grammar.people
    if grammar.quantity is not None or out.quantity == 1:
        out.quantity = grammar.quantity
    out.said, out.own_budget = grammar.said, grammar.own_budget
    if out.intent == "set_quantity" and grammar.quantity_shift:
        out.quantity, out.quantity_shift = None, grammar.quantity_shift
    if out.intent in ("remove", "set_quantity") and not out.target:     # the words name it even if the model did not
        out.target = grammar.target or (None if grammar.unexplained else grammar.query)
    out.delegated, out.feast = grammar.delegated or model.delegated, grammar.feast or model.feast
    if out.prefer and not grammar.prefer and not out.model_copy(update={"prefer": None}).has_request:
        out.prefer = None  # "something nice" is not a request for the top-rated dish; ask instead
    if out.intent == "browse" and grammar.intent != "browse":  # "jain food, gluten free" wants food, not a catalogue
        out.intent = "refine" if grammar.intent == "refine" else "order"
    if grammar.intent == "add" and out.intent in ("order", "browse", "refine"):   # they said "add", not "instead"
        out.intent = "add"
    if out.intent in ("cancel_order", "clear_cart") and grammar.intent != out.intent:
        return Turn(notes=["did_you_mean_" + out.intent])
    return out

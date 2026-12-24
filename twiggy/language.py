"""Normalize food requests into filters. No catalogue descriptions enter this layer."""

import re

from .commerce import DISHES, RESTAURANTS

NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "chaar": 4,
    "paanch": 5,
    "das": 10,
}
ALLERGY_TERMS = {
    "peanut": r"peanuts?|groundnuts?|moongfali",
    "tree_nut": r"tree[ _-]?nuts?|cashews?|almonds?",
    "soy": r"soya?",
    "egg": r"eggs?|anda",
    "dairy": r"dairy|milk|doodh|lactose",
    "shellfish": r"shellfish|prawns?|shrimp|crab",
    "gluten": r"gluten|wheat",
}
NAMES = sorted({d["name"].split(" (")[0].lower() for d in DISHES.values()}, key=len, reverse=True)
TERMS = {
    "paneer",
    "egg",
    "noodles",
    "manchurian",
    "dosa",
    "idli",
    "vada",
    "upma",
    "chicken",
    "mutton",
    "biryani",
    "fish",
    "prawn",
    "crab",
    "quinoa",
    "salad",
    "chaat",
    "sprouts",
    "thali",
    "paratha",
    "khichdi",
    "rice",
    "kulfi",
    "brownie",
    "custard",
    "chikki",
    "rasmalai",
    "chole",
    "sambar",
    "kathi",
    "roll",
    "pav",
    "makhani",
    "jamun",
    "puri",
    "dal",
    "dabeli",
}
UNSUPPORTED = {
    "pizza",
    "burger",
    "sushi",
    "pasta",
    "tacos",
    "ice cream",
    "sandwich",
    "ramen",
    "momos",
    "samosa",
    "coffee",
    "tea",
    "biryani",
}
CUISINES = {
    "south indian": "South Indian",
    "north indian": "North Indian",
    "chinese": "Chinese",
    "street food": "Street Food",
    "dessert": "Desserts",
    "sweet": "Desserts",
    "meetha": "Desserts",
    "mithai": "Desserts",
    "seafood": "Seafood",
    "healthy": "Healthy",
}


def normalize(raw):
    s = raw.casefold().strip()
    s = re.sub(r"(?<=\d),(?=\d{3})", "", s)
    s = re.sub(
        r"\b(biryanis|dosas|parathas|sweets|desserts|rolls|brownies|eggs|prawns|burgers)\b",
        lambda m: m[1][:-1],
        s,
    )
    s = re.sub(r"\b(non[- ]?vegetarian|non[- ]veg)\b", "nonveg", s)
    s = re.sub(r"\b(biriyani|biryaini)\b", "biryani", s)
    s = re.sub(r"\b(teekha|tikha|teekhi|teekhe|chatpata|masaledar)\b", "spicy", s)
    s = re.sub(
        r"\b(kam spicy|not spicy|less hot|low spice|without spice|non spicy|halka)\b", "mild", s
    )
    return re.sub(r"\s+", " ", s)


def quantity(s):
    words = "|".join(NUMBERS)
    value = re.search(
        rf"\b(?:make (?:that|it)|change (?:that|it) to|for|quantity|qty|set to|kar do)\s+(\d+|{words})\b(?!\s*(?:min|rupee|rs\b))",
        s,
    )
    if not value:
        value = re.search(
            rf"\b(\d+|{words})\s+(?:plates?\b|portions?\b|people\b|of\b|{'|'.join(TERMS)}\b|masala\b|hakka\b|gulab\b|veg\b|kadai\b|hyderabadi\b|fried\b|butter\b|chilli\b)",
            s,
        )
    if not value:
        value = re.fullmatch(rf"(?:make it )?(\d+|{words})(?: please| kar do)?[.!]?", s)
    if value:
        return int(value[1]) if value[1].isdigit() else NUMBERS[value[1]]
    return None


def budget(s):
    # "Within 30 min" is a time constraint, even alongside a separate price.
    s = re.sub(r"\d+\s*(?:mins?|minutes?|hours?)\b", "", s)
    match = re.search(
        r"(under|below|less than|within|up to|upto|max(?:imum)?(?: of)?|budget(?: of)?|at most|no more than|cheaper than|<=?)\s*(?:₹|rs\.?|inr)?\s*(\d+)",
        s,
    )
    if match:
        return int(match[2]) - (match[1] in {"under", "below", "less than", "cheaper than", "<"})
    match = re.search(
        r"(?:₹\s*|rs\.?\s*|inr\s*)(\d+)|(\d+)\s*(?:rupees?|rs\b|ke andar|se kam|rupaye)", s
    )
    if match:
        return int(match[1] or match[2]) - ("se kam" in s)
    return None


def extract(s):
    filters = {}
    minute = re.search(r"(\d+)\s*(?:mins?|minutes?|minute mein)\b", s)
    if minute:
        filters["max_eta"] = int(minute[1])
    if "half an hour" in s:
        filters["max_eta"] = 30
    if re.search(r"\b(?:mild|light|less spicy|low heat|halka|no spice)\b", s):
        filters["max_spice"] = 2
    elif re.search(r"\b(?:spicy|hot|fiery)\b", s):
        filters["min_spice"] = 4
    if re.search(r"\bjain\b", s):
        filters["diet"] = "jain"
    elif re.search(r"\b(eggetarian|eggitarian)\b", s):
        filters["diet"] = "eggetarian"
    elif re.search(r"\b(vegetarian|veg|meatless|no meat|no chicken|no nonveg)\b", s):
        filters["veg"] = True
    elif "nonveg" in s:
        filters["veg"] = False
    if "vegan" in s:
        filters["veg"] = True
    exclude = set()
    for name, words in ALLERGY_TERMS.items():
        pattern = rf"\b(?:{words})\b"
        if re.search(
            r"(?:no |allerg(?:y|ic)(?: to)? |without |avoid |exclude |free of |can't have |don't want |bina )[^,.]{0,28}?"
            + pattern,
            s,
        ) or re.search(pattern + r"[\s-]*(?:free|nahi|mat|allergy|ke bina)\b", s):
            exclude.add(name)
    if re.search(r"\b(?:no nuts|nut[- ]free|nut allergy|allergic to nuts|without nuts)\b", s):
        exclude.update(("peanut", "tree_nut"))
    if "vegan" in s:
        exclude.update(("dairy", "egg"))
    if exclude:
        filters["exclude_allergens"] = sorted(exclude)
    rating = re.search(r"(?:rated?|rating|above|at least)\s*(\d(?:\.\d)?)\s*(?:\+|stars?)?", s)
    if rating and float(rating[1]) <= 5:
        filters["min_rating"] = float(rating[1])
    for term, name in CUISINES.items():
        if re.search(rf"\b{term}\b", s):
            filters["cuisine"] = name
            break
    if "healthy" in s and "light" in s:
        filters.pop("cuisine", None)
    cleaned = s
    for name in exclude:
        cleaned = re.sub(rf"\b(?:{ALLERGY_TERMS[name]})\b", "", cleaned)
    cleaned = re.sub(r"\bno (?:chicken|meat|nonveg)\b", "", cleaned)
    rid = next(
        (
            r["id"]
            for r in RESTAURANTS.values()
            if re.search(r"\b" + re.escape(r["name"].lower()) + r"\b", s)
        ),
        None,
    )
    ridmatch = re.search(r"\br\d{3}\b", s)
    if ridmatch:
        rid = ridmatch[0].upper()
    if rid and rid in RESTAURANTS:
        cleaned = cleaned.replace(RESTAURANTS[rid]["name"].lower(), "")
    did = re.search(r"\bd\d{4}\b", s)
    dish = next(
        (name for name in NAMES if re.search(r"\b" + re.escape(name) + r"\b", cleaned)), None
    )
    if not dish:
        dish = " ".join(
            dict.fromkeys(
                w for w in re.findall(r"[a-z]+", cleaned) if w in TERMS or w in UNSUPPORTED
            )
        )
    if "ice cream" in cleaned:
        dish = "ice cream"
    if did:
        dish = did[0].upper()
    if dish:
        filters["query"] = dish
    if rid:
        filters["query"] = (rid + " " + filters.get("query", "")).strip()
    return filters

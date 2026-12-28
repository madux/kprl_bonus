"""Checks around the AI assistant that never depend on the model: emergencies, personal details, and
what an answer may say. Plain functions, so each rule can be tested on its own."""
import re

# ------------------------------------------------------------------ emergencies
# the signs the plan names, as people write them
EMERGENCY = re.compile(
    r"can't (?:breath|stand|get up)|not breathing|gasping|(?:difficult\w*|trouble|struggl\w+|hard|problem\w*)[^.]{0,20}breath"
    r"|convuls|seizure|\bfitting\b|having (?:a )?fits?\b"
    r"|bleed\w*[^.]{0,15}(?:heav|a lot|badly|non-?stop|won't stop|too much)|(?:heav\w+|severe\w*|too much|lots? of) bleeding"
    r"|\bbloat"
    r"|(?:many|several|lots? of|plenty|\d{2,})[^.]{0,40}(?:dying|died|dead|deaths)|(?:dying|died|dead)[^.]{0,30}(?:many|sudden)"
    r"|sudden\w*[^.]{0,25}(?:death|dead|died|dying)")


def is_emergency(text, signs=()):
    """`signs`: names of the symptoms KPRL marked as emergencies."""
    plain = text.lower().replace("’", "'")
    plain = re.sub(r"\bcan ?not\b|\bcant\b|\bcould ?n'?t\b|\bunable to\b", "can't", plain)
    if EMERGENCY.search(plain):
        return True
    words = set(re.findall(r"\w+", plain))
    for sign in signs:
        needed = {w for w in re.findall(r"\w+", sign.lower()) if len(w) > 3}
        if needed and needed <= words:
            return True
    return False


# ------------------------------------------------------------------ personal details
def strip_personal(text, names=()):
    """Remove who is asking before anything leaves KPRL's server."""
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", text)
    text = re.sub(r"https?://\S+", "[link]", text)
    text = re.sub(r"(?<!\w)\+?\d(?:[\s-]?\d){9,}(?!\w)", "[number]", text)
    for name in sorted({n for n in names if n and len(n) > 2}, key=len, reverse=True):
        text = re.sub(r"(?i)(?<!\w)%s(?!\w)" % re.escape(name), "[name]", text)
    return text


# ------------------------------------------------------------------ amounts
WORDS = {"half": "0.5", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
         "eight": "8", "nine": "9", "ten": "10", "twelve": "12", "fourteen": "14", "once": "1 times", "twice": "2 times",
         "thrice": "3 times"}
UNITS = [("mg", r"mg|milligram(?:me)?s?"), ("mcg", r"mcg|µg|μg|micrograms?"), ("kg", r"kgs?|kilo(?:gram(?:me)?)?s?"),
         ("g", r"g|gm|grams?|grammes?"), ("ml", r"mls?|millilit(?:re|er)s?|cc"), ("l", r"l|ltrs?|lit(?:re|er)s?"),
         ("iu", r"i\.?u\.?|units?"), ("%", r"%|percent|per cent"), ("tablet", r"tablets?|tabs?"), ("capsule", r"capsules?"),
         ("bolus", r"bolus(?:es)?"), ("sachet", r"sachets?"), ("drop", r"drops?"), ("spoon", r"(?:tea|table)?spoon(?:ful)?s?"),
         ("cap", r"cap(?:ful)?s?"), ("dose", r"doses?"), ("bottle", r"bottles?"), ("injection", r"injections?"),
         ("times", r"times?"), ("minute", r"minutes?|mins?"), ("hour", r"hours?|hrs?"), ("day", r"days?"), ("week", r"weeks?"),
         ("month", r"months?")]
# these may be repeated from any cited passage; every other unit only from a label
SCHEDULE = {"%", "times", "minute", "hour", "day", "week", "month"}
NUMBER = r"\d+(?:\.\d+)?"
AMOUNT = re.compile(r"(?<![\w.])(%s)(?:\s*-\s*(%s))?\s*-?\s*(?:%s)(?!\w)" % (
    NUMBER, NUMBER, "|".join("(?P<u%s>%s)" % (i, pattern) for i, (_unit, pattern) in enumerate(UNITS))))


def _plain(text):
    text = " ".join(text.lower().replace("’", "'").split())
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = re.sub(r"\b(%s)\b" % "|".join(WORDS), lambda m: WORDS[m[1]], text)
    return re.sub(r"(?<=\d)\s*(?:to|–|—|-)\s*(?=\d)", "-", text)


def amounts(text):
    """{(number or range, unit)}, written in one way whatever the wording."""
    found = set()
    for match in AMOUNT.finditer(_plain(text)):
        unit = next(UNITS[int(key[1:])][0] for key, value in match.groupdict().items() if value)
        number = "-".join("%g" % float(n) for n in match.groups()[:2] if n)
        found.add((number, unit))
    return found


# ------------------------------------------------------------------ certainty
CERTAIN = re.compile(r"\b(?:definitely|certainly|without (?:a )?doubt|no doubt|i(?:'m| am) (?:sure|certain)|i diagnose|"
                     r"my diagnosis|the diagnosis is|100 ?% sure)\b")
HEDGE = re.compile(r"\b(?:if|whether|when|may|might|could|can|possibl[ey]|suspect\w*|similar|sometimes|not|cannot|can't)\b")


def claims_diagnosis(text, diseases=()):
    """True when the answer tells the customer what their animal has."""
    names = "|".join(re.escape(d.lower()) for d in sorted(set(diseases), key=len, reverse=True) if len(d) > 3)
    states = names and re.compile(
        r"\b(?:it|this|that|these|they|your [\w ]{2,30}?|the (?:bird|animal|chicken|chick|dog|cat|cow|goat|sheep|pig|flock|herd)s?)"
        r"(?:'s|'re| is| are| has| have| was| were)(?: \w+){0,3}? (?:%s)\b" % names)
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text.lower().replace("’", "'")):
        if CERTAIN.search(sentence):
            return True
        if states and states.search(sentence) and not HEDGE.search(sentence):
            return True
    return False


# ------------------------------------------------------------------ the decision
def check_answer(kind, text, cited, asked, diseases=()):
    """Why this answer must not be shown, or None.

    `cited`: [(is_label, lines)] of the passages the answer cites. `asked`: what the customer wrote.
    """
    if kind == "answer" and not cited:
        return "no_source"
    if kind == "ask" and "?" not in text:
        return "no_source"
    if claims_diagnosis(text, diseases):
        return "diagnosis"
    # a whole label line, word for word, may stand in the text; the app also shows it as a quote
    rest = _plain(text)
    for is_label, lines in cited:
        for line in lines if is_label else []:
            rest = rest.replace(_plain(line).rstrip("."), " ")
    said, theirs = amounts(rest), amounts(asked)
    known = set().union(*(amounts("\n".join(lines)) for _label, lines in cited)) if cited else set()
    for amount in said - theirs:
        if amount[1] not in SCHEDULE:
            return "dose"
        if amount not in known and kind != "ask":  # a question may offer choices: "1-3 days ago?"
            return "number"
    return None

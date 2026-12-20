"""Voice/text-to-structured-data interpretation.

Input is a transcript (speech-to-text happens on the device/browser or a pluggable STT provider). The parser is
deterministic and returns a *proposal* with per-field confidence. Nothing is saved until the user confirms, and
uncertain fields are flagged so the UI forces review."""
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

NUMBER_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100,
    # common Hindi numerals (romanised)
    "ek": 1, "do": 2, "teen": 3, "char": 4, "paanch": 5, "panch": 5, "chhe": 6, "saat": 7, "aath": 8, "nau": 9,
    "das": 10, "bees": 20, "pachas": 50, "sau": 100,
}
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8}

INTENTS = {
    "mortality": r"\b(died|dead|death|deaths|mortality|mara|mare|mar gaye|maut)\b",
    "feed": r"\b(feed|dana|daana|bags? of feed)\b",
    "water": r"\b(water|paani|pani|drinker|nipple)\b",
    "environment": r"\b(temperature|temp|degrees?|humidity|°c)\b",
    "weight": r"\b(weigh(t|ed)?|average weight|avg weight|grams?|kg each)\b",
    "cleaning": r"\b(clean(ed|ing)?|safai|washed)\b",
    "maintenance": r"\b(broken|not working|repair|leak(ing)?|fan|motor|generator|problem)\b",
}


def _words_to_numbers(text: str) -> str:
    tokens = re.split(r"(\s+|-)", text)
    out, acc, pending = [], 0, False
    for tok in tokens:
        w = tok.lower().strip()
        if w in NUMBER_WORDS:
            v = NUMBER_WORDS[w]
            if v == 100 and pending:
                acc = (acc or 1) * 100
            else:
                acc += v
            pending = True
            continue
        if pending and (w == "" or w == "-" or tok.isspace()):
            continue
        if pending:
            out.append(f" {acc} ")
            acc, pending = 0, False
        out.append(tok)
    if pending:
        out.append(f" {acc}")
    return re.sub(r"\s+", " ", "".join(out)).strip()


@dataclass
class VoiceProposal:
    intent: str | None
    fields: dict = field(default_factory=dict)
    confidence: dict = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    normalized_text: str = ""

    @property
    def overall_confidence(self) -> float:
        if not self.intent:
            return 0.0
        vals = list(self.confidence.values()) or [0.0]
        return round(min(vals) if self.missing == [] else min(vals) * 0.5, 3)

    def as_dict(self) -> dict:
        return {"intent": self.intent, "fields": self.fields, "confidence": self.confidence, "missing": self.missing,
                "warnings": self.warnings, "normalized_text": self.normalized_text,
                "overall_confidence": self.overall_confidence, "requires_confirmation": True,
                "data_category": "ai_interpretation"}


def _date(text: str, today: date) -> tuple[date, float]:
    t = text.lower()
    if "yesterday" in t or "kal" in t:
        return today - timedelta(days=1), 0.9
    if "today" in t or "aaj" in t:
        return today, 1.0
    return today, 0.7  # assumed — flagged lower so the UI highlights it


def _shed(text: str, shed_names: dict[int, str]) -> tuple[int | None, float]:
    t = text.lower()
    # exact shed name match first
    for sid, name in sorted(shed_names.items(), key=lambda kv: -len(kv[1])):
        if name and re.search(rf"\b{re.escape(name.lower())}\b", t):
            return sid, 1.0
    m = re.search(r"\bshed\s*(?:no\.?|number|#)?\s*(\d+)\b", t) or re.search(r"\b(\d+)(?:st|nd|rd|th)?\s+shed\b", t)
    num = int(m.group(1)) if m else None
    if num is None:
        for w, n in ORDINALS.items():
            if re.search(rf"\b{w}\s+shed\b", t):
                num = n
    if num is None:
        return (next(iter(shed_names)), 0.6) if len(shed_names) == 1 else (None, 0.0)
    for sid, name in shed_names.items():
        if re.search(rf"\b{num}\b", name or ""):
            return sid, 0.9
    return None, 0.0


def parse_transcript(text: str, shed_names: dict[int, str], today: date | None = None) -> VoiceProposal:
    today = today or date.today()
    norm = _words_to_numbers(text)
    low = norm.lower()
    scores = {k: len(re.findall(p, low)) for k, p in INTENTS.items()}
    best = max(scores, key=scores.get)
    intent = best if scores[best] > 0 else None
    p = VoiceProposal(intent=intent, normalized_text=norm)
    if not intent:
        p.warnings.append("Could not understand what to record. Please choose the record type.")
        return p
    if sum(1 for v in scores.values() if v) > 1:
        p.warnings.append("The sentence mentions more than one kind of record; please check the type.")

    d, dc = _date(low, today)
    p.fields["record_date"], p.confidence["record_date"] = d.isoformat(), dc
    sid, sc = _shed(low, shed_names)
    if sid is None:
        p.missing.append("shed_id")
    else:
        p.fields["shed_id"], p.confidence["shed_id"] = sid, sc

    # remove shed numbers before extracting quantities
    qty_text = re.sub(r"\bshed\s*(?:no\.?|number|#)?\s*\d+\b|\b\d+(?:st|nd|rd|th)?\s+shed\b", " ", low)
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", qty_text)]

    def take(key: str, value, conf: float):
        p.fields[key], p.confidence[key] = value, conf

    if intent == "mortality":
        ints = [n for n in nums if n.is_integer()]
        if ints:
            take("count", int(ints[0]), 0.95 if len(ints) == 1 else 0.6)
        else:
            p.missing.append("count")
    elif intent == "feed":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kilo|kilos|bags?)", qty_text)
        if m:
            qty, unit = float(m.group(1)), m.group(2)
            if unit.startswith("bag"):
                p.warnings.append("Quantity given in bags; enter the kg per bag to convert.")
                take("bags", qty, 0.9)
                p.missing.append("quantity_kg")
            else:
                take("quantity_kg", qty, 0.95)
        elif nums:
            take("quantity_kg", nums[0], 0.6)
        else:
            p.missing.append("quantity_kg")
        take("entry_type", "received" if re.search(r"\b(received|arrived|delivered|aaya)\b", low) else "consumed",
             0.8)
    elif intent == "water":
        m = re.search(r"(\d+(?:\.\d+)?)\s*(l|litre|litres|liter|liters)\b", qty_text)
        if m:
            take("consumption_litres", float(m.group(1)), 0.95)
        if re.search(r"\b(no water|not available|band)\b", low):
            take("availability", "none", 0.85)
        elif re.search(r"\blow\b", low):
            take("availability", "low", 0.8)
        else:
            take("availability", "ok", 0.7)
        if re.search(r"\bleak", low):
            take("issue", "leak", 0.85)
        if re.search(r"\bclean", low):
            take("line_cleaned", True, 0.85)
    elif intent == "environment":
        m = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:°\s*c|degrees?|deg|c\b)", qty_text)
        if m:
            take("temperature_c", float(m.group(1)), 0.9)
        h = re.search(r"humidity\D{0,10}(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*%", qty_text)
        if h:
            take("humidity_pct", float(h.group(1) or h.group(2)), 0.9)
        if "temperature_c" not in p.fields and "humidity_pct" not in p.fields:
            p.missing.append("temperature_c")
    elif intent == "weight":
        g = re.search(r"(\d+(?:\.\d+)?)\s*(g|gm|grams?)\b", qty_text)
        k = re.search(r"(\d+(?:\.\d+)?)\s*(kg|kilo)", qty_text)
        avg = float(g.group(1)) / 1000 if g else float(k.group(1)) if k else None
        s = re.search(r"(\d+)\s*(birds?|samples?)", qty_text)
        if avg:
            take("average_weight_kg", round(avg, 4), 0.85)
        else:
            p.missing.append("average_weight_kg")
        if s:
            take("sample_size", int(s.group(1)), 0.9)
        else:
            p.missing.append("sample_size")
    elif intent == "cleaning":
        area = next((a for a in ("drinkers", "feeders", "litter", "equipment") if a[:-1] in low), "shed")
        take("area", area, 0.8)
    elif intent == "maintenance":
        take("title", text.strip()[:150], 0.7)
        take("priority", "high" if re.search(r"\b(urgent|not working|broken)\b", low) else "medium", 0.6)
    return p

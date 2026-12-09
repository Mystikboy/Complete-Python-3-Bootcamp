"""Merchant -> MCC lookup.

There is no free public "what MCC does merchant X use" API, so the lookup
layers several sources, most trusted first:

1. MCCs you (or your spouse) confirmed from a statement / bank app (shared)
2. Curated hints for common Singapore merchants (data/merchants.yaml)
3. Brand MCCs from the Visa/Mastercard list (airlines 3000-3350, car rental,
   hotel chains 3501-3999)
4. Keyword rules ("restaurant" -> 5812, "clinic" -> 8011 ...)
5. Optional: Claude with web search (tracker/ai_lookup.py)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import MerchantMapping
from .reference import mcc_description, mcc_table, merchant_hints

CONFIDENCE_ORDER = {"confirmed": 0, "high": 1, "medium": 2, "low": 3, "guess": 4}

_SUFFIXES = re.compile(
    r"\b(pte|ltd|limited|llp|inc|co|corp|corporation|company|singapore|sg|sgp|the)\b\.?", re.I
)


@dataclass
class MccCandidate:
    mcc: str
    description: str
    confidence: str
    source: str
    note: str = ""


def normalise_merchant(name: str) -> str:
    s = (name or "").lower()
    s = re.sub(r"[*#]+", " ", s)
    s = _SUFFIXES.sub(" ", s)
    s = re.sub(r"[^a-z0-9&+.' /-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


KEYWORDS: list[tuple[str, str, str]] = [
    (r"\b(hospital|medical cent(re|er))\b", "8062", "Hospital"),
    (r"\b(clinic|polyclinic|doctor|gp|physician|medical)\b", "8011", "Doctors / clinics"),
    (r"\b(dental|dentist)\b", "8021", "Dentists"),
    (r"\b(pharmacy|chemist|drugstore)\b", "5912", "Pharmacy"),
    (r"\b(optical|optician|optometr)\w*", "8043", "Opticians"),
    (r"\b(vet|veterinary|animal clinic)\b", "0742", "Veterinary"),
    (r"\b(hotel|resort|inn|hostel|motel|suites)\b", "7011", "Hotels (brand hotels may use 3501-3999)"),
    (r"\b(airline|airways|air lines)\b", "4511", "Airlines (brand airlines use 3000-3350)"),
    (r"\b(travel|tours?|holidays)\b", "4722", "Travel agency"),
    (r"\b(car rental|rent a car|rent-a-car)\b", "7512", "Car rental"),
    (r"\b(taxi|cab|limousine|limo|ride)\b", "4121", "Taxi / ride-hailing"),
    (r"\b(parking|car ?park)\b", "7523", "Parking"),
    (r"\b(petrol|fuel|gas station|service station)\b", "5541", "Petrol station"),
    (r"\b(supermarket|hypermarket|grocer|grocery|mart)\b", "5411", "Supermarket"),
    (r"\b(bakery|bakehouse|patisserie|cake)\b", "5462", "Bakery"),
    (r"\b(bar|pub|lounge|wine bar)\b", "5813", "Bars"),
    (r"\b(coffee|cafe|kopi|bubble tea|boba|tea house)\b", "5814", "Cafe / fast food"),
    (r"\b(restaurant|bistro|dining|kitchen|eatery|grill|steakhouse|sushi|ramen|hotpot|"
     r"zi char|seafood|food|noodle|dim sum|bbq)\b", "5812", "Restaurant"),
    (r"\b(fast food|burger|pizza|fried chicken)\b", "5814", "Fast food"),
    (r"\b(florist|flower)\w*", "5992", "Florist"),
    (r"\b(salon|hair|barber|nail)\b", "7230", "Beauty / hair salon"),
    (r"\b(spa|massage|facial|wellness)\b", "7298", "Health & beauty spa"),
    (r"\b(gym|fitness|yoga|pilates|crossfit)\b", "7997", "Clubs / fitness"),
    (r"\b(cinema|cineplex|movie)\b", "7832", "Cinema"),
    (r"\b(school|tuition|academy|enrichment|learning cent(re|er)|education)\b", "8299", "Education (often excluded)"),
    (r"\b(university|polytechnic|college)\b", "8220", "Colleges & universities (often excluded)"),
    (r"\b(childcare|child care|preschool|kindergarten|infant care)\b", "8351", "Child care"),
    (r"\b(insurance|assurance)\b", "6300", "Insurance (often excluded)"),
    (r"\b(town council|ministry|government|authority)\b", "9399", "Government services (excluded)"),
    (r"\b(charity|foundation|donation)\b", "8398", "Charity (excluded)"),
    (r"\b(church|temple|mosque)\b", "8661", "Religious organisation (excluded)"),
    (r"\b(telco|mobile plan|broadband|fibre)\b", "4814", "Telecom"),
    (r"\b(electronics|digital|gadgets?|computer)\b", "5732", "Electronics"),
    (r"\b(furniture|mattress|sofa)\b", "5712", "Furniture"),
    (r"\b(book|books|bookstore)\b", "5942", "Bookstore"),
    (r"\b(toys?|hobby)\b", "5945", "Toys & hobby"),
    (r"\b(jewel|jewelry|jewellery|gold)\w*", "5944", "Jewellery"),
    (r"\b(shoes?|footwear)\b", "5661", "Shoe store"),
    (r"\b(fashion|boutique|apparel|clothing|wear)\b", "5651", "Clothing"),
    (r"\b(cosmetics?|beauty|skincare)\b", "5977", "Cosmetics"),
    (r"\b(pet|pets)\b", "5995", "Pet shop"),
    (r"\b(laundry|dry clean)\w*", "7210", "Laundry"),
    (r"\b(courier|logistics|delivery service)\b", "4215", "Courier"),
    (r"\b(hardware|diy|paint)\b", "5251", "Hardware"),
    (r"\b(top ?up|e-?wallet|wallet load)\b", "6540", "Stored-value top-up (excluded)"),
]

_GENERIC_BRAND_WORDS = {
    "airlines", "airline", "air", "airways", "hotels", "hotel", "inns", "inn", "resorts",
    "resort", "rent", "a", "car", "rental", "the", "and", "&", "international", "lines",
    "suites", "group", "of", "de", "la", "le", "motel", "motels", "lodge", "lodges",
    "singapore", "china", "japan", "thai", "malaysia", "malaysian", "korean", "america",
    "american", "british", "pacific", "asia", "asian", "national", "royal", "eastern",
    "western", "southern", "northern", "united", "express", "city", "grand", "park",
    "world", "new", "golden", "garden", "plaza", "regal", "star", "sun", "ocean", "sea",
}


def _brand_candidates(key: str) -> list[MccCandidate]:
    words = set(re.findall(r"[a-z0-9-]+", key))
    out = []
    for mcc, info in mcc_table().items():
        n = int(mcc)
        if not 3000 <= n <= 3999:
            continue
        desc = info["description"].lower()
        if desc in key and len(desc) >= 5:
            out.append((mcc, info["description"]))
            continue
        tokens = [w for w in re.findall(r"[a-z0-9-]+", desc) if w not in _GENERIC_BRAND_WORDS]
        if tokens and all(t in words for t in tokens) and max(len(t) for t in tokens) >= 5:
            out.append((mcc, info["description"]))
    cands = []
    for mcc, desc in out[:3]:
        n = int(mcc)
        generic = "4511" if n <= 3350 else ("7512" if n <= 3500 else "7011")
        cands.append(MccCandidate(mcc, desc, "medium", "Visa/Mastercard brand MCC list",
                                  f"Charges are often processed under the generic code {generic} instead."))
        cands.append(MccCandidate(generic, mcc_description(generic), "medium", "Generic code for this type"))
    return cands


def lookup(merchant: str, mappings: list[MerchantMapping] | None = None) -> list[MccCandidate]:
    key = normalise_merchant(merchant)
    if not key:
        return []
    out: list[MccCandidate] = []

    for m in mappings or []:
        if m.deleted or not m.merchant_key:
            continue
        if m.merchant_key == key or (len(m.merchant_key) >= 4 and m.merchant_key in key):
            src = "Confirmed by you" if m.source == "confirmed" else f"Saved ({m.source})"
            out.append(MccCandidate(m.mcc, mcc_description(m.mcc),
                                    "confirmed" if m.source == "confirmed" else "medium", src, m.notes))

    padded = f" {key} "
    for hint in merchant_hints():
        if any(p.lower() in padded or p.lower() in key for p in hint["patterns"]):
            note = hint.get("note", "")
            out.append(MccCandidate(hint["mcc"], mcc_description(hint["mcc"]),
                                    hint.get("confidence", "medium"), f"Curated: {hint['name']}", note))
            for alt in hint.get("alternates", []):
                out.append(MccCandidate(alt, mcc_description(alt), "low", f"Curated alternate: {hint['name']}"))
            break

    out.extend(_brand_candidates(key))

    for pattern, mcc, label in KEYWORDS:
        if re.search(pattern, key):
            out.append(MccCandidate(mcc, mcc_description(mcc), "guess", f"Keyword rule: {label}"))

    best: dict[str, MccCandidate] = {}
    for c in out:
        cur = best.get(c.mcc)
        if cur is None or CONFIDENCE_ORDER[c.confidence] < CONFIDENCE_ORDER[cur.confidence]:
            best[c.mcc] = c
    seen_order = []
    for c in out:
        if c.mcc not in seen_order:
            seen_order.append(c.mcc)
    ranked = sorted(best.values(), key=lambda c: (CONFIDENCE_ORDER[c.confidence], seen_order.index(c.mcc)))
    return ranked[:6]


def search_mcc_table(query: str, limit: int = 25) -> list[tuple[str, str]]:
    q = (query or "").strip().lower()
    if not q:
        return []
    rows = []
    for mcc, info in mcc_table().items():
        if mcc.startswith(q) or q in info["description"].lower() or q in info["range"].lower():
            rows.append((mcc, info["description"]))
    return rows[:limit]

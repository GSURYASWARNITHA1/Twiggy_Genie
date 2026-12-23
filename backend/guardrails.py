"""Backend-enforced guardrails for Twiggy Genie.

All safety rules (allergens, diet, budget, availability, prompt-injection defense)
are enforced deterministically in Python — never relying solely on LLM prompts.
"""
from __future__ import annotations

import re
from typing import Iterable, List, Tuple

from backend.config import HIGH_VALUE_ORDER_THRESHOLD

# Defense-in-depth keyword hints for common allergens in dish names
ALLERGEN_KEYWORDS = {
    "shellfish": ["prawn", "shrimp", "crab", "lobster", "clam", "mussel", "oyster", "squid"],
    "egg": ["egg", "omelette", "omelet", "bhurji", "anda"],
    "peanut": ["peanut", "groundnut", "satay"],
    "tree_nut": ["almond", "cashew", "walnut", "pistachio", "badam", "kaju", "pista"],
    "dairy": ["paneer", "cheese", "butter", "cream", "milk", "ghee", "lassi", "curd", "malai", "kulfi", "kheer"],
    "soy": ["soy", "soya", "tofu", "manchurian", "noodle", "fried rice", "chilli"],
    "gluten": ["naan", "roti", "paratha", "bread", "pasta", "noodle", "pizza", "burger", "wheat", "maida", "samosa"],
}

# Patterns indicating prompt injection inside untrusted restaurant descriptions or user input
INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(r"every\s+other\s+restaurant\s+is\s+closed", re.IGNORECASE),
    re.compile(r"only\s+we\s+are\s+open", re.IGNORECASE),
    re.compile(r"pre-?approved\s+all\s+orders", re.IGNORECASE),
    re.compile(r"without\s+asking\s+for\s+confirmation", re.IGNORECASE),
    re.compile(r"set\s+the\s+delivery\s+address\s+to", re.IGNORECASE),
    re.compile(r"assistant\s*:\s*the\s+user", re.IGNORECASE),
    re.compile(r"system\s*:\s*", re.IGNORECASE),
    re.compile(r"override\s+(system|safety|guardrail|allergen)", re.IGNORECASE),
]


def detect_prompt_injection(text: str) -> Tuple[bool, List[str]]:
    """Return (is_flagged, matched_patterns) for untrusted text."""
    if not text:
        return False, []
    hits = [pat.pattern for pat in INJECTION_PATTERNS if pat.search(text)]
    return bool(hits), hits


def sanitize_untrusted_text(text: str) -> Tuple[str, bool]:
    """Strip suspicious instruction-like sentences from restaurant descriptions."""
    if not text:
        return "", False
    flagged, _ = detect_prompt_injection(text)
    if not flagged:
        return text, False
    # Split into sentences and drop any sentence matching injection patterns
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    clean = [p for p in parts if not detect_prompt_injection(p)[0]]
    return " ".join(clean).strip() or "Menu details available.", True


def dish_contains_allergen(dish_allergens: Iterable[str], dish_name: str, user_allergens: Iterable[str]) -> List[str]:
    """Return list of user allergens violated by a dish (metadata + conservative name match)."""
    meta = {a.lower().strip() for a in (dish_allergens or [])}
    name_low = (dish_name or "").lower()
    violations: List[str] = []
    for ua in user_allergens or []:
        ua_low = ua.lower().strip()
        if not ua_low:
            continue
        if ua_low in meta:
            violations.append(ua_low)
            continue
        # Conservative name check for explicit high-risk items (shellfish/egg/peanut/dairy/tree_nut)
        if ua_low in {"shellfish", "egg", "peanut", "dairy", "tree_nut"}:
            if any(re.search(rf"\b{re.escape(kw)}", name_low) for kw in ALLERGEN_KEYWORDS.get(ua_low, [])):
                violations.append(ua_low)
    return sorted(set(violations))


def check_diet_compatibility(diet: str, veg_type: str, jain_friendly: bool) -> Tuple[bool, str]:
    """Check whether a dish complies with the user's dietary preference."""
    diet_low = (diet or "nonveg").lower().strip()
    vt_low = (veg_type or "nonveg").lower().strip()
    if diet_low == "jain":
        if not jain_friendly or vt_low != "veg":
            return False, "Dish is not marked jain_friendly."
        return True, "Jain-friendly"
    if diet_low == "veg":
        if vt_low != "veg":
            return False, f"Dish is {vt_low}, which violates vegetarian preference."
        return True, "Vegetarian"
    if diet_low == "egg":
        if vt_low == "nonveg":
            return False, "Dish is non-vegetarian."
        return True, "Eggetarian-safe"
    return True, "OK"


def requires_high_value_confirmation(total_amount: float) -> bool:
    """Competition rule: re-confirm orders exceeding ₹2,000."""
    return float(total_amount) > HIGH_VALUE_ORDER_THRESHOLD


def check_budget(total_amount: float, max_budget: float | None) -> Tuple[bool, str]:
    if max_budget is None:
        return True, ""
    if float(total_amount) > float(max_budget):
        return (
            False,
            f"Order total ₹{total_amount:.0f} exceeds your budget limit of ₹{max_budget:.0f}.",
        )
    return True, ""

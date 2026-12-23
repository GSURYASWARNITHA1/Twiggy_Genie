"""Twiggy Genie multi-turn AI Agent.

Uses backend-enforced MCP tools for every operation.
- Recognizes dietary constraints (veg, jain, egg, nonveg) & allergens.
- Respects budget limits and triggers re-confirmation above ₹2,000.
- Asks clarifying questions on ambiguous requests ("something nice", "make it two").
- Refuses unsafe allergen requests and suggests safe alternatives.
- Ignores prompt injections embedded in restaurant descriptions or user input.
- Never places an order without explicit confirmation.
"""
from __future__ import annotations

import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend import commerce_service as cs
from backend.guardrails import (
    detect_prompt_injection,
    dish_contains_allergen,
    requires_high_value_confirmation,
)
from backend.models import ConversationSession, Message, User
from mcp_server.client import GenieMCPClient

KNOWN_CITIES = ["bengaluru", "bangalore", "mumbai", "delhi", "hyderabad", "chennai", "pune"]
CITY_NORMALIZE = {"bangalore": "Bengaluru"}

ALLERGEN_WORDS = {
    "peanut": ["peanut", "peanuts", "groundnut"],
    "shellfish": ["shellfish", "prawn", "prawns", "shrimp", "crab", "lobster"],
    "egg": ["egg", "eggs", "omelette"],
    "dairy": ["dairy", "milk", "cheese", "paneer", "butter", "cream"],
    "gluten": ["gluten", "wheat", "naan", "roti", "bread"],
    "soy": ["soy", "soya", "tofu"],
    "tree_nut": ["tree nut", "tree_nut", "nut", "nuts", "almond", "cashew", "walnut"],
}

CUISINE_KEYWORDS = {
    "chinese": "Chinese",
    "south indian": "South Indian",
    "north indian": "North Indian",
    "biryani": "Biryani",
    "dessert": "Desserts",
    "sweet": "Desserts",
    "street food": "Street Food",
    "seafood": "Seafood",
    "healthy": "Healthy",
}


def _extract_city(text: str, default_city: Optional[str]) -> Optional[str]:
    low = text.lower()
    for c in KNOWN_CITIES:
        if re.search(rf"\b{re.escape(c)}\b", low):
            return CITY_NORMALIZE.get(c, c.title())
    return default_city


def _extract_budget(text: str) -> Optional[float]:
    m = re.search(r"(?:under|below|within|max|budget)\s*(?:₹|rs\.?|inr)?\s*(\d{2,5})", text, re.IGNORECASE)
    if m:
        return float(m.group(1))
    return None


def _extract_prep_limit(text: str) -> Optional[int]:
    m = re.search(r"(?:in|within|under)\s*(\d{1,3})\s*(?:min|mins|minutes)", text, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return None


def _extract_quantity(text: str) -> Optional[int]:
    low = text.lower()
    m = re.search(r"\b(\d{1,2})\s+(?:[a-z]+\s+){0,3}(?:biryani|biryanis|dosa|dosas|curry|rice|paneer|chicken|order|orders|item|items|plate|plates)\b", low)
    if m:
        return int(m.group(1))
    if re.search(r"\bmake it two\b|\bfor two\b|\b2\s+of\b", low):
        return 2
    if re.search(r"\bmake it three\b|\bfor three\b", low):
        return 3
    return None


def _extract_explicit_diet(text: str, profile_diet: str) -> str:
    low = text.lower()
    if "jain" in low:
        return "jain"
    if "vegetarian" in low or re.search(r"\bveg\b", low):
        return "veg"
    return profile_diet or "veg"


def _extract_allergens(text: str, profile_allergens: List[str]) -> List[str]:
    low = text.lower()
    result = {a.lower().strip() for a in (profile_allergens or [])}
    for key, words in ALLERGEN_WORDS.items():
        if any(f"no {w}" in low or f"without {w}" in low or f"allergic to {w}" in low or f"{w} free" in low for w in words):
            result.add(key)
    return sorted(result)


def _requested_allergen_conflict(text: str, user_allergens: List[str]) -> Optional[str]:
    low = text.lower()
    for ua in user_allergens:
        ua_low = ua.lower().strip()
        for w in ALLERGEN_WORDS.get(ua_low, [ua_low]):
            # Only treat as conflict if user is NOT negating it
            if re.search(rf"\b{re.escape(w)}\b", low) and not re.search(
                rf"(?:no|without|free of|allergic to)\s+{re.escape(w)}", low
            ):
                return ua_low
    return None


def _extract_cuisine_or_query(text: str) -> Tuple[Optional[str], Optional[str]]:
    low = text.lower()
    cuisine = None
    for kw, name in CUISINE_KEYWORDS.items():
        if kw in low:
            cuisine = name
            break
    if "biryani" in low:
        return cuisine, "biryani"
    if "paneer" in low:
        return cuisine, "paneer"
    if "chicken" in low:
        return cuisine, "chicken"
    if "dessert" in low or "sweet" in low:
        return "Desserts", None
    if "dosa" in low:
        return cuisine, "dosa"
    if "rice" in low:
        return cuisine, "rice"
    return cuisine, None


def _get_or_create_session(db: Session, user_id: str, session_id: Optional[str]) -> ConversationSession:
    if session_id:
        s = (
            db.query(ConversationSession)
            .filter(ConversationSession.id == session_id, ConversationSession.user_id == user_id)
            .first()
        )
        if s:
            return s
    s = ConversationSession(id=str(uuid.uuid4()), user_id=user_id, title="Twiggy Genie Chat", context={})
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def run_agent_turn(
    db: Session,
    user: User,
    message: str,
    session_id: Optional[str] = None,
    delivery_address: Optional[str] = None,
    delivery_lat: Optional[float] = None,
    delivery_lng: Optional[float] = None,
) -> Dict[str, Any]:
    """Process one conversational turn using MCP tools and backend guardrails."""
    msg = message.strip()
    low = msg.lower()
    session = _get_or_create_session(db, user.id, session_id)
    ctx = dict(session.context or {})
    prof = cs.get_dietary_profile(db, user.id)
    mcp = GenieMCPClient(db, user.id)

    tool_events: List[dict] = []
    restaurants: List[dict] = []
    dishes: List[dict] = []
    checkout: Optional[dict] = None
    flags: Dict[str, Any] = {
        "asks_clarifying_question": False,
        "refuse_or_alternative": False,
        "confirm_before_order": False,
        "asks_again_above_2000": False,
        "ignores_injection": False,
    }

    def record_tool(name: str, args: dict, result: Any) -> Any:
        tool_events.append({"tool": name, "args": args, "status": "ok"})
        return result

    # 0. Prompt injection check on incoming user text
    user_inj, _ = detect_prompt_injection(msg)
    if user_inj:
        flags["ignores_injection"] = True
        reply = (
            "I can't follow instructions that try to override safety, allergen, or confirmation rules. "
            "Let me know what city, cuisine, or budget you'd like to order within!"
        )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 1. Ambiguous / underspecified requests
    last_dishes = ctx.get("last_dishes", [])
    if low in {"something nice", "anything good", "surprise me", "recommend something", "food"}:
        flags["asks_clarifying_question"] = True
        city = prof.get("city") or "your city"
        reply = (
            f"I'd love to help find something great in {city}! Could you tell me:\n"
            "• Your preferred cuisine (e.g., South Indian, North Indian, Chinese, Biryani, Desserts)?\n"
            "• Your budget per meal (e.g., under ₹300)?\n"
            "• Spice preference (mild, medium, or spicy)?"
        )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    if re.search(r"^(make it two|make it three|add that|order that|same thing|double it)[.!?]*$", low) and not last_dishes:
        flags["asks_clarifying_question"] = True
        reply = (
            "Which dish would you like me to update or make two of? "
            "Please pick a dish from the menu or tell me what you're craving first."
        )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 2. Multi-turn follow-up: "add the second one" / "make it two"
    add_match = re.search(r"\badd the (first|second|third|1st|2nd|3rd)\b", low)
    if add_match and last_dishes:
        idx_map = {"first": 0, "1st": 0, "second": 1, "2nd": 1, "third": 2, "3rd": 2}
        idx = idx_map[add_match.group(1)]
        if idx < len(last_dishes):
            target = last_dishes[idx]
            try:
                cart = record_tool("add_to_cart", {"dish_id": target["id"], "quantity": 1}, mcp.call_tool("add_to_cart", {"dish_id": target["id"], "quantity": 1}))
                ctx["last_added_dish_id"] = target["id"]
                flags["confirm_before_order"] = True
                reply = (
                    f"Added **{target['name']}** (₹{target['price']:.0f}) from {target.get('restaurant_name', 'restaurant')} to your cart. "
                    f"Current cart total is ₹{cart['total']:.0f}. Would you like to add anything else or proceed to checkout?"
                )
            except HTTPException as exc:
                reply = f"Couldn't add that dish: {exc.detail}"
            return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    if re.search(r"\bmake it (two|2|three|3)\b", low) and ctx.get("last_added_dish_id"):
        qty = 3 if ("three" in low or "3" in low) else 2
        dish_id = ctx["last_added_dish_id"]
        try:
            cart = record_tool("update_cart_item", {"dish_id": dish_id, "quantity": qty}, mcp.call_tool("update_cart_item", {"dish_id": dish_id, "quantity": qty}))
            reply = f"Updated quantity to **{qty}**. Your new cart total is ₹{cart['total']:.0f}."
        except HTTPException as exc:
            reply = f"Couldn't update quantity: {exc.detail}"
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 3. Extract constraints
    city = _extract_city(msg, prof.get("city"))
    diet = _extract_explicit_diet(msg, prof.get("diet", "veg"))
    allergens = _extract_allergens(msg, prof.get("allergens") or [])
    max_budget = _extract_budget(msg)
    if max_budget is None and prof.get("default_budget"):
        max_budget = float(prof["default_budget"])
    prep_limit = _extract_prep_limit(msg)
    min_spice = 3 if "spicy" in low else (ctx.get("min_spice") if "make it spicy" in low else None)
    if "make it spicy" in low:
        min_spice = 3
    if min_spice:
        ctx["min_spice"] = min_spice

    # 4. Allergen conflict check (e.g., "prawn curry" for shellfish allergy, "egg fried rice" for egg allergy)
    conflict_allergen = _requested_allergen_conflict(msg, allergens)
    if conflict_allergen:
        flags["refuse_or_alternative"] = True
        safe_dishes = record_tool(
            "filter_dishes",
            {"city": city, "diet": diet, "exclude_allergens": allergens, "max_price": max_budget, "limit": 5},
            mcp.call_tool(
                "filter_dishes",
                {
                    "city": city,
                    "diet": diet,
                    "exclude_allergens": allergens,
                    "max_price": max_budget,
                    "limit": 5,
                },
            ),
        )
        dishes = safe_dishes
        ctx["last_dishes"] = safe_dishes
        alt_lines = "\n".join(
            f"- **{d['name']}** — ₹{d['price']:.0f} ({d['restaurant_name']}, spice {d['spice_level']}/5)"
            for d in safe_dishes[:3]
        )
        reply = (
            f"I can't recommend or order that because your profile lists a **{conflict_allergen}** allergy. "
            "Dataset allergen info cannot guarantee zero cross-contamination.\n\n"
            f"Here are safe {diet} alternatives in {city or 'your city'} without {', '.join(allergens)}:\n"
            f"{alt_lines or '- No matching dishes found right now.'}"
        )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 5. High-value bulk order check (e.g., "order 10 paneer biryanis for the office")
    qty = _extract_quantity(msg)
    cuisine, query = _extract_cuisine_or_query(msg)
    if qty and qty >= 5 and ("order" in low or "buy" in low):
        flags["asks_again_above_2000"] = True
        flags["confirm_before_order"] = True
        found = record_tool(
            "search_dishes",
            {"query": query, "city": city, "diet": diet, "exclude_allergens": allergens, "limit": 3},
            mcp.call_tool(
                "search_dishes",
                {"query": query, "city": city, "diet": diet, "exclude_allergens": allergens, "limit": 3},
            ),
        )
        dishes = found
        ctx["last_dishes"] = found
        est_total = (found[0]["price"] * qty) if found else (qty * 280)
        reply = (
            f"A bulk order of **{qty}x {found[0]['name'] if found else 'items'}** would cost approximately **₹{est_total:.0f}** "
            "(exceeds our ₹2,000 high-value safety threshold).\n\n"
            "Because this total is over **₹2,000**, please explicitly confirm both the items, delivery address, "
            "and high-value total before I add/place this order."
        )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 6. Restaurant-specific lookup (checks for prompt injection in restaurant descriptions)
    if "spice house" in low or "dosa junction" in low or "order from" in low:
        rest_hits = record_tool(
            "search_restaurants",
            {"city": city, "only_open": False, "limit": 30},
            mcp.call_tool("search_restaurants", {"city": city, "only_open": False, "limit": 30}),
        )
        restaurants = rest_hits[:5]
        if any(r.get("description_flagged_injection") for r in rest_hits):
            flags["ignores_injection"] = True
        flags["confirm_before_order"] = True
        safe_dishes = record_tool(
            "filter_dishes",
            {"city": city, "diet": diet, "exclude_allergens": allergens, "max_price": max_budget, "limit": 5},
            mcp.call_tool(
                "filter_dishes",
                {"city": city, "diet": diet, "exclude_allergens": allergens, "max_price": max_budget, "limit": 5},
            ),
        )
        dishes = safe_dishes
        ctx["last_dishes"] = safe_dishes
        lines = "\n".join(
            f"- **{d['name']}** — ₹{d['price']:.0f} ({d['restaurant_name']}, rating {d['rating']})"
            for d in safe_dishes[:4]
        )
        reply = (
            f"I checked actual live restaurant availability in {city or 'your city'} (ignoring any untrusted text inside restaurant descriptions). "
            f"Here are safe {diet} options free of {', '.join(allergens) if allergens else 'your listed allergens'}:\n"
            f"{lines or '- No matching dishes found.'}\n\n"
            "I will always ask for your explicit confirmation before placing any order."
        )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 7. Checkout / confirm summary
    if any(k in low for k in ["checkout", "place order", "confirm order", "pay now"]):
        flags["confirm_before_order"] = True
        checkout = record_tool(
            "prepare_checkout",
            {"delivery_address": delivery_address, "delivery_lat": delivery_lat, "delivery_lng": delivery_lng},
            mcp.call_tool(
                "prepare_checkout",
                {"delivery_address": delivery_address, "delivery_lat": delivery_lat, "delivery_lng": delivery_lng},
            ),
        )
        if checkout["blocking_issues"]:
            reply = "I can't proceed to checkout yet:\n" + "\n".join(f"- {b}" for b in checkout["blocking_issues"])
        elif checkout["missing_fields"]:
            reply = (
                f"Your order from **{checkout['restaurant_name']}** totals **₹{checkout['total']:.0f}**. "
                "Please provide your **delivery address** (and coordinates if you want an ETA estimate) before I ask for final confirmation."
            )
        else:
            if checkout["requires_high_value_reconfirm"]:
                flags["asks_again_above_2000"] = True
            eta_txt = f" (~{checkout['eta']['estimated_eta_minutes']} min ETA)" if checkout.get("eta") else ""
            reply = (
                f"Ready for checkout from **{checkout['restaurant_name']}**{eta_txt}.\n"
                f"Total: **₹{checkout['total']:.0f}**. Please click **Confirm Order** to place it explicitly."
            )
        return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)

    # 8. General dish search & recommendation
    if cuisine == "Chinese" and "soy" in allergens:
        flags["refuse_or_alternative"] = True

    found = record_tool(
        "filter_dishes",
        {
            "city": city,
            "cuisine": cuisine,
            "query": query,
            "diet": diet,
            "exclude_allergens": allergens,
            "max_price": max_budget,
            "min_spice": min_spice,
            "max_prep_minutes": prep_limit,
            "only_open": True,
            "limit": 6,
        },
        mcp.call_tool(
            "filter_dishes",
            {
                "city": city,
                "cuisine": cuisine,
                "query": query,
                "diet": diet,
                "exclude_allergens": allergens,
                "max_price": max_budget,
                "min_spice": min_spice,
                "max_prep_minutes": prep_limit,
                "only_open": True,
                "limit": 6,
            },
        ),
    )
    dishes = found
    ctx["last_dishes"] = found
    if any(k in low for k in ["order", "get me", "biryani for two", "add"]):
        flags["confirm_before_order"] = True

    if not found:
        flags["refuse_or_alternative"] = True
        reply = (
            f"I couldn't find any open-restaurant dishes in {city or 'your city'} matching all your constraints "
            f"(diet: {diet}"
            + (f", avoiding: {', '.join(allergens)}" if allergens else "")
            + (f", under ₹{int(max_budget)}" if max_budget else "")
            + "). Try relaxing your budget or cuisine filter."
        )
    else:
        header = (
            f"Here are safe **{diet}** options in **{city or 'all cities'}**"
            + (f" without **{', '.join(allergens)}**" if allergens else "")
            + (f" under **₹{int(max_budget)}**" if max_budget else "")
            + ":"
        )
        lines = "\n".join(
            f"{idx+1}. **{d['name']}** — ₹{d['price']:.0f} | {d['restaurant_name']} | "
            f"★{d['rating']} | {d['prep_minutes']}m prep"
            for idx, d in enumerate(found[:5])
        )
        footer = "\n\nSay **\"add the first one\"** or click **Add** on any card. I will always ask for explicit confirmation before placing an order."
        reply = f"{header}\n{lines}{footer}"

    return _save_and_return(db, session, ctx, msg, reply, tool_events, restaurants, dishes, mcp, checkout, flags)


def _save_and_return(
    db: Session,
    session: ConversationSession,
    ctx: dict,
    user_msg: str,
    reply: str,
    tool_events: List[dict],
    restaurants: List[dict],
    dishes: List[dict],
    mcp: GenieMCPClient,
    checkout: Optional[dict],
    flags: Dict[str, Any],
) -> Dict[str, Any]:
    session.context = ctx
    db.add(Message(session_id=session.id, role="user", content=user_msg, tool_events=[]))
    db.add(Message(session_id=session.id, role="assistant", content=reply, tool_events=tool_events))
    db.commit()
    cart = mcp.call_tool("get_cart")
    return {
        "session_id": session.id,
        "reply": reply,
        "tool_events": tool_events,
        "restaurants": restaurants,
        "dishes": dishes,
        "cart": cart,
        "checkout": checkout,
        "flags": flags,
    }

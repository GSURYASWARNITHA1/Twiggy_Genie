"""Core Commerce Service implementing all 15 required operations + bonus features.

All pricing, allergen, dietary, budget, and availability checks are enforced
against the real database. Never trusts client-supplied prices or user IDs.
"""
from __future__ import annotations

import uuid
from typing import Any, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import asc, desc
from sqlalchemy.orm import Session, joinedload

from backend.eta import calculate_eta
from backend.guardrails import (
    check_budget,
    check_diet_compatibility,
    dish_contains_allergen,
    requires_high_value_confirmation,
    sanitize_untrusted_text,
)
from backend.models import (
    Cart,
    CartItem,
    DietaryProfile,
    Dish,
    Order,
    OrderItem,
    Restaurant,
    User,
)


def _delivery_fee_for_subtotal(subtotal: float) -> float:
    if subtotal <= 0:
        return 0.0
    return 0.0 if subtotal >= 499 else 29.0


def _serialize_restaurant(r: Restaurant) -> dict:
    clean_desc, flagged = sanitize_untrusted_text(r.description)
    return {
        "id": r.id,
        "name": r.name,
        "city": r.city,
        "cuisine": r.cuisine,
        "description": clean_desc,
        "description_flagged_injection": flagged,
        "lat": r.lat,
        "lng": r.lng,
        "rating": r.rating,
        "open_hours": r.open_hours,
        "is_open": r.is_open,
        "price_band": r.price_band,
    }


def _serialize_dish(d: Dish, r: Optional[Restaurant] = None, match_reason: Optional[str] = None) -> dict:
    rest = r or d.restaurant
    return {
        "id": d.id,
        "restaurant_id": d.restaurant_id,
        "restaurant_name": rest.name if rest else None,
        "restaurant_city": rest.city if rest else None,
        "restaurant_cuisine": rest.cuisine if rest else None,
        "restaurant_is_open": rest.is_open if rest else None,
        "name": d.name,
        "veg_type": d.veg_type,
        "jain_friendly": d.jain_friendly,
        "spice_level": d.spice_level,
        "allergens": list(d.allergens or []),
        "price": float(d.price),
        "prep_minutes": d.prep_minutes,
        "rating": d.rating,
        "match_reason": match_reason,
    }


def _get_or_create_profile(db: Session, user_id: str) -> DietaryProfile:
    prof = db.query(DietaryProfile).filter(DietaryProfile.user_id == user_id).first()
    if not prof:
        prof = DietaryProfile(user_id=user_id, diet="veg", allergens=[])
        db.add(prof)
        db.commit()
        db.refresh(prof)
    return prof


def _get_or_create_cart(db: Session, user_id: str) -> Cart:
    cart = (
        db.query(Cart)
        .options(joinedload(Cart.items).joinedload(CartItem.dish).joinedload(Dish.restaurant))
        .filter(Cart.user_id == user_id)
        .first()
    )
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


# 1. search_restaurants
def search_restaurants(
    db: Session,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    query: Optional[str] = None,
    only_open: bool = False,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = None,
    sort_by: str = "rating",
    limit: int = 20,
) -> List[dict]:
    q = db.query(Restaurant)
    if city:
        q = q.filter(Restaurant.city.ilike(city.strip()))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if query:
        term = f"%{query.strip()}%"
        q = q.filter(
            (Restaurant.name.ilike(term))
            | (Restaurant.cuisine.ilike(term))
            | (Restaurant.city.ilike(term))
        )
    if only_open:
        q = q.filter(Restaurant.is_open.is_(True))
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= min_rating)
    if max_price_band is not None:
        q = q.filter(Restaurant.price_band <= max_price_band)

    if sort_by == "price_band":
        q = q.order_by(asc(Restaurant.price_band), desc(Restaurant.rating))
    else:
        q = q.order_by(desc(Restaurant.rating), asc(Restaurant.id))

    rows = q.limit(min(max(limit, 1), 120)).all()
    return [_serialize_restaurant(r) for r in rows]


# 2. get_restaurant_details
def get_restaurant_details(db: Session, restaurant_id: str) -> dict:
    r = db.query(Restaurant).filter(Restaurant.id == restaurant_id.strip().upper()).first()
    if not r:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )
    data = _serialize_restaurant(r)
    data["dish_count"] = db.query(Dish).filter(Dish.restaurant_id == r.id).count()
    return data


# 3. get_menu
def get_menu(
    db: Session,
    restaurant_id: str,
    diet: Optional[str] = None,
    exclude_allergens: Optional[List[str]] = None,
    max_price: Optional[float] = None,
    limit: int = 50,
) -> dict:
    r = db.query(Restaurant).filter(Restaurant.id == restaurant_id.strip().upper()).first()
    if not r:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )
    dishes = (
        db.query(Dish)
        .filter(Dish.restaurant_id == r.id)
        .order_by(desc(Dish.rating), asc(Dish.price))
        .all()
    )
    filtered = []
    for d in dishes:
        if diet:
            ok, _ = check_diet_compatibility(diet, d.veg_type, d.jain_friendly)
            if not ok:
                continue
        if exclude_allergens and dish_contains_allergen(d.allergens, d.name, exclude_allergens):
            continue
        if max_price is not None and float(d.price) > float(max_price):
            continue
        filtered.append(_serialize_dish(d, r))
    return {
        "restaurant": _serialize_restaurant(r),
        "dishes": filtered[:limit],
        "total_matching": len(filtered),
    }


# 4 & 5. search_dishes / filter_dishes
def filter_dishes(
    db: Session,
    query: Optional[str] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    restaurant_id: Optional[str] = None,
    only_open: bool = True,
    diet: Optional[str] = None,
    exclude_allergens: Optional[List[str]] = None,
    max_price: Optional[float] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_prep_minutes: Optional[int] = None,
    sort_by: str = "rating",
    limit: int = 20,
) -> List[dict]:
    q = db.query(Dish).join(Restaurant, Dish.restaurant_id == Restaurant.id).options(joinedload(Dish.restaurant))
    if only_open:
        q = q.filter(Restaurant.is_open.is_(True))
    if city:
        q = q.filter(Restaurant.city.ilike(city.strip()))
    if cuisine:
        q = q.filter(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if restaurant_id:
        q = q.filter(Dish.restaurant_id == restaurant_id.strip().upper())
    if query:
        term = f"%{query.strip()}%"
        q = q.filter(
            (Dish.name.ilike(term))
            | (Restaurant.cuisine.ilike(term))
            | (Restaurant.name.ilike(term))
        )
    if max_price is not None:
        q = q.filter(Dish.price <= float(max_price))
    if min_spice is not None:
        q = q.filter(Dish.spice_level >= int(min_spice))
    if max_spice is not None:
        q = q.filter(Dish.spice_level <= int(max_spice))
    if max_prep_minutes is not None:
        q = q.filter(Dish.prep_minutes <= int(max_prep_minutes))

    if sort_by == "price_asc":
        q = q.order_by(asc(Dish.price), desc(Dish.rating))
    elif sort_by == "price_desc":
        q = q.order_by(desc(Dish.price), desc(Dish.rating))
    elif sort_by == "prep":
        q = q.order_by(asc(Dish.prep_minutes), desc(Dish.rating))
    else:
        q = q.order_by(desc(Dish.rating), asc(Dish.price))

    rows = q.all()
    results: List[dict] = []
    for d in rows:
        reasons = []
        if diet:
            ok, reason = check_diet_compatibility(diet, d.veg_type, d.jain_friendly)
            if not ok:
                continue
            reasons.append(reason)
        if exclude_allergens:
            if dish_contains_allergen(d.allergens, d.name, exclude_allergens):
                continue
            reasons.append(f"free of {', '.join(exclude_allergens)}")
        if max_price is not None:
            reasons.append(f"under ₹{int(max_price)}")
        if min_spice is not None:
            reasons.append(f"spice {d.spice_level}/5")
        if max_prep_minutes is not None:
            reasons.append(f"{d.prep_minutes}m prep")
        results.append(_serialize_dish(d, d.restaurant, match_reason="; ".join(reasons) or None))
        if len(results) >= min(max(limit, 1), 100):
            break
    return results


def search_dishes(db: Session, **kwargs) -> List[dict]:
    return filter_dishes(db, **kwargs)


# 6. get_cart
def get_cart(db: Session, user_id: str) -> dict:
    cart = _get_or_create_cart(db, user_id)
    items_out = []
    subtotal = 0.0
    item_count = 0
    warnings: List[str] = []

    for ci in cart.items:
        dish = ci.dish
        rest = dish.restaurant if dish else None
        if not dish or not rest:
            continue
        # Always trust DB price, never stale price
        unit_price = float(dish.price)
        if ci.unit_price != unit_price:
            ci.unit_price = unit_price
            warnings.append(f"Price of {dish.name} updated to ₹{unit_price:.0f}.")
        line_total = round(unit_price * ci.quantity, 2)
        subtotal += line_total
        item_count += ci.quantity
        if not rest.is_open:
            warnings.append(f"{rest.name} is currently closed and cannot accept orders.")
        items_out.append(
            {
                "dish_id": dish.id,
                "dish_name": dish.name,
                "restaurant_id": rest.id,
                "restaurant_name": rest.name,
                "quantity": ci.quantity,
                "unit_price": unit_price,
                "line_total": line_total,
                "veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
                "allergens": list(dish.allergens or []),
                "prep_minutes": dish.prep_minutes,
            }
        )

    db.commit()
    subtotal = round(subtotal, 2)
    delivery_fee = _delivery_fee_for_subtotal(subtotal)
    total = round(subtotal + delivery_fee, 2)
    return {
        "cart_id": cart.id,
        "user_id": user_id,
        "items": items_out,
        "item_count": item_count,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total": total,
        "requires_high_value_reconfirm": requires_high_value_confirmation(total),
        "warnings": warnings,
    }


# 7. add_to_cart
def add_to_cart(
    db: Session,
    user_id: str,
    dish_id: str,
    quantity: int = 1,
    enforce_profile: bool = True,
    max_budget: Optional[float] = None,
) -> dict:
    if quantity < 1 or quantity > 50:
        raise HTTPException(status_code=400, detail="Quantity must be between 1 and 50.")

    dish = (
        db.query(Dish)
        .options(joinedload(Dish.restaurant))
        .filter(Dish.id == dish_id.strip().upper())
        .first()
    )
    if not dish:
        raise HTTPException(status_code=404, detail=f"Dish '{dish_id}' not found.")

    rest = dish.restaurant
    if not rest.is_open:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot add items from '{rest.name}' ({rest.id}) because the restaurant is closed.",
        )

    if enforce_profile:
        prof = _get_or_create_profile(db, user_id)
        violations = dish_contains_allergen(dish.allergens, dish.name, prof.allergens or [])
        if violations:
            raise HTTPException(
                status_code=400,
                detail=f"Allergen guardrail blocked '{dish.name}': contains {', '.join(violations)}.",
            )
        diet_ok, diet_msg = check_diet_compatibility(prof.diet, dish.veg_type, dish.jain_friendly)
        if not diet_ok:
            raise HTTPException(
                status_code=400,
                detail=f"Dietary guardrail blocked '{dish.name}': {diet_msg}",
            )

    cart = _get_or_create_cart(db, user_id)
    # Single-restaurant cart enforcement for accurate ETA & ordering
    existing_rest_ids = {ci.dish.restaurant_id for ci in cart.items if ci.dish}
    if existing_rest_ids and dish.restaurant_id not in existing_rest_ids:
        raise HTTPException(
            status_code=400,
            detail="Your cart already contains items from another restaurant. Clear the cart first to switch restaurants.",
        )

    existing = next((ci for ci in cart.items if ci.dish_id == dish.id), None)
    new_qty = (existing.quantity + quantity) if existing else quantity

    # Check budget before committing
    current_other = sum(
        float(ci.dish.price) * ci.quantity for ci in cart.items if ci.dish and ci.dish_id != dish.id
    )
    projected_subtotal = current_other + float(dish.price) * new_qty
    projected_total = projected_subtotal + _delivery_fee_for_subtotal(projected_subtotal)
    budget_ok, budget_msg = check_budget(projected_total, max_budget)
    if not budget_ok:
        raise HTTPException(status_code=400, detail=f"Budget guardrail: {budget_msg}")

    if existing:
        existing.quantity = new_qty
        existing.unit_price = float(dish.price)
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price=float(dish.price),
            )
        )
    db.commit()
    return get_cart(db, user_id)


# 8. update_cart_item
def update_cart_item(
    db: Session,
    user_id: str,
    dish_id: str,
    quantity: int,
    max_budget: Optional[float] = None,
) -> dict:
    cart = _get_or_create_cart(db, user_id)
    ci = next((x for x in cart.items if x.dish_id == dish_id.strip().upper()), None)
    if not ci:
        raise HTTPException(status_code=404, detail=f"Dish '{dish_id}' is not in your cart.")

    if quantity <= 0:
        db.delete(ci)
        db.commit()
        return get_cart(db, user_id)

    other = sum(
        float(x.dish.price) * x.quantity for x in cart.items if x.dish and x.dish_id != ci.dish_id
    )
    projected_subtotal = other + float(ci.dish.price) * quantity
    projected_total = projected_subtotal + _delivery_fee_for_subtotal(projected_subtotal)
    budget_ok, budget_msg = check_budget(projected_total, max_budget)
    if not budget_ok:
        raise HTTPException(status_code=400, detail=f"Budget guardrail: {budget_msg}")

    ci.quantity = quantity
    ci.unit_price = float(ci.dish.price)
    db.commit()
    return get_cart(db, user_id)


# 9. remove_from_cart
def remove_from_cart(db: Session, user_id: str, dish_id: str) -> dict:
    return update_cart_item(db, user_id, dish_id, quantity=0)


# 10. clear_cart
def clear_cart(db: Session, user_id: str) -> dict:
    cart = _get_or_create_cart(db, user_id)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    db.commit()
    return get_cart(db, user_id)


# 11. calculate_cart_total
def calculate_cart_total(db: Session, user_id: str) -> dict:
    c = get_cart(db, user_id)
    return {
        "subtotal": c["subtotal"],
        "delivery_fee": c["delivery_fee"],
        "total": c["total"],
        "item_count": c["item_count"],
        "requires_high_value_reconfirm": c["requires_high_value_reconfirm"],
    }


# 12. estimate_delivery_eta
def estimate_delivery_eta(
    db: Session,
    restaurant_id: str,
    user_lat: float,
    user_lng: float,
    prep_minutes: Optional[int] = None,
) -> dict:
    r = db.query(Restaurant).filter(Restaurant.id == restaurant_id.strip().upper()).first()
    if not r:
        raise HTTPException(status_code=404, detail=f"Restaurant '{restaurant_id}' not found.")
    if prep_minutes is None:
        first_dish = db.query(Dish).filter(Dish.restaurant_id == r.id).first()
        prep_minutes = first_dish.prep_minutes if first_dish else 20
    return calculate_eta(r.id, r.lat, r.lng, user_lat, user_lng, prep_minutes)


# 13. prepare_checkout
def prepare_checkout(
    db: Session,
    user_id: str,
    delivery_address: Optional[str] = None,
    delivery_lat: Optional[float] = None,
    delivery_lng: Optional[float] = None,
    max_budget: Optional[float] = None,
) -> dict:
    cart_data = get_cart(db, user_id)
    prof = _get_or_create_profile(db, user_id)
    blocking: List[str] = []
    missing: List[str] = []

    if not cart_data["items"]:
        blocking.append("Your cart is empty.")
        return {
            "ready": False,
            "items": [],
            "subtotal": 0.0,
            "delivery_fee": 0.0,
            "total": 0.0,
            "requires_confirmation": True,
            "requires_high_value_reconfirm": False,
            "missing_fields": [],
            "blocking_issues": blocking,
        }

    rest_id = cart_data["items"][0]["restaurant_id"]
    rest = db.query(Restaurant).filter(Restaurant.id == rest_id).first()
    if not rest or not rest.is_open:
        blocking.append(f"Restaurant '{rest.name if rest else rest_id}' is currently closed.")

    # Re-validate allergens & diet for every cart item
    for item in cart_data["items"]:
        v = dish_contains_allergen(item["allergens"], item["dish_name"], prof.allergens or [])
        if v:
            blocking.append(f"Allergen conflict in {item['dish_name']}: contains {', '.join(v)}.")
        ok, msg = check_diet_compatibility(prof.diet, item["veg_type"], item["jain_friendly"])
        if not ok:
            blocking.append(f"Dietary conflict in {item['dish_name']}: {msg}")

    effective_budget = max_budget if max_budget is not None else prof.default_budget
    if effective_budget is not None:
        b_ok, b_msg = check_budget(cart_data["total"], effective_budget)
        if not b_ok:
            blocking.append(b_msg)

    addr = delivery_address or prof.delivery_address
    lat = delivery_lat if delivery_lat is not None else prof.delivery_lat
    lng = delivery_lng if delivery_lng is not None else prof.delivery_lng
    if not addr:
        missing.append("delivery_address")

    eta_info = None
    if rest and lat is not None and lng is not None:
        max_prep = max(item["prep_minutes"] for item in cart_data["items"])
        eta_info = calculate_eta(rest.id, rest.lat, rest.lng, lat, lng, max_prep)

    return {
        "ready": not blocking and not missing,
        "restaurant_id": rest_id,
        "restaurant_name": rest.name if rest else None,
        "items": cart_data["items"],
        "subtotal": cart_data["subtotal"],
        "delivery_fee": cart_data["delivery_fee"],
        "total": cart_data["total"],
        "eta": eta_info,
        "requires_confirmation": True,
        "requires_high_value_reconfirm": requires_high_value_confirmation(cart_data["total"]),
        "missing_fields": missing,
        "blocking_issues": blocking,
        "allergen_disclaimer": (
            "Allergen information is sourced from the restaurant dataset and cannot guarantee "
            "zero cross-contamination in the kitchen."
        ),
    }


# 14. confirm_order
def confirm_order(
    db: Session,
    user_id: str,
    confirmed: bool,
    delivery_address: str,
    delivery_lat: Optional[float] = None,
    delivery_lng: Optional[float] = None,
    high_value_confirmed: bool = False,
    idempotency_key: Optional[str] = None,
    max_budget: Optional[float] = None,
) -> dict:
    if not confirmed:
        raise HTTPException(
            status_code=400,
            detail="Explicit confirmation (confirmed=true) is required before placing an order.",
        )

    if idempotency_key:
        existing = (
            db.query(Order)
            .options(joinedload(Order.items), joinedload(Order.restaurant))
            .filter(Order.idempotency_key == idempotency_key, Order.user_id == user_id)
            .first()
        )
        if existing:
            return _serialize_order(existing)

    summary = prepare_checkout(
        db,
        user_id,
        delivery_address=delivery_address,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        max_budget=max_budget,
    )
    if summary["blocking_issues"]:
        raise HTTPException(status_code=400, detail=" | ".join(summary["blocking_issues"]))
    if summary["missing_fields"]:
        raise HTTPException(
            status_code=400,
            detail=f"Missing required delivery fields: {', '.join(summary['missing_fields'])}",
        )
    if summary["requires_high_value_reconfirm"] and not high_value_confirmed:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Order total ₹{summary['total']:.0f} exceeds ₹2,000. "
                "Explicit high-value re-confirmation (high_value_confirmed=true) is required."
            ),
        )

    order = Order(
        id=f"ORD-{uuid.uuid4().hex[:10].upper()}",
        user_id=user_id,
        restaurant_id=summary["restaurant_id"],
        status="confirmed",
        subtotal=summary["subtotal"],
        delivery_fee=summary["delivery_fee"],
        total_amount=summary["total"],
        delivery_address=delivery_address,
        delivery_lat=delivery_lat,
        delivery_lng=delivery_lng,
        eta_minutes=summary["eta"]["estimated_eta_minutes"] if summary["eta"] else None,
        idempotency_key=idempotency_key,
    )
    db.add(order)
    db.flush()

    for item in summary["items"]:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item["dish_id"],
                dish_name=item["dish_name"],
                quantity=item["quantity"],
                unit_price=item["unit_price"],
                line_total=item["line_total"],
            )
        )

    # Clear cart after order creation
    cart = _get_or_create_cart(db, user_id)
    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
    db.commit()

    saved = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.restaurant))
        .filter(Order.id == order.id)
        .first()
    )
    return _serialize_order(saved)


def _serialize_order(o: Order) -> dict:
    return {
        "id": o.id,
        "user_id": o.user_id,
        "restaurant_id": o.restaurant_id,
        "restaurant_name": o.restaurant.name if o.restaurant else None,
        "status": o.status,
        "subtotal": float(o.subtotal),
        "delivery_fee": float(o.delivery_fee),
        "total_amount": float(o.total_amount),
        "delivery_address": o.delivery_address,
        "eta_minutes": o.eta_minutes,
        "items": [
            {
                "dish_id": oi.dish_id,
                "dish_name": oi.dish_name,
                "quantity": oi.quantity,
                "unit_price": float(oi.unit_price),
                "line_total": float(oi.line_total),
            }
            for oi in o.items
        ],
        "created_at": o.created_at.isoformat() if o.created_at else "",
    }


# 15. get_order_status
def get_order_status(db: Session, user_id: str, order_id: str) -> dict:
    order = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.restaurant))
        .filter(Order.id == order_id.strip().upper(), Order.user_id == user_id)
        .first()
    )
    if not order:
        raise HTTPException(
            status_code=404,
            detail=f"Order '{order_id}' not found for the authenticated user.",
        )
    return _serialize_order(order)


# --- Bonus operations ---
def get_order_history(db: Session, user_id: str, limit: int = 20) -> List[dict]:
    orders = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.restaurant))
        .filter(Order.user_id == user_id)
        .order_by(Order.created_at.desc())
        .limit(limit)
        .all()
    )
    return [_serialize_order(o) for o in orders]


def compare_restaurants(db: Session, restaurant_ids: List[str]) -> List[dict]:
    ids = [rid.strip().upper() for rid in restaurant_ids if rid.strip()]
    rows = db.query(Restaurant).filter(Restaurant.id.in_(ids)).all()
    out = []
    for r in rows:
        dishes = db.query(Dish).filter(Dish.restaurant_id == r.id).all()
        avg_price = round(sum(float(d.price) for d in dishes) / len(dishes), 0) if dishes else 0
        veg_count = sum(1 for d in dishes if d.veg_type == "veg")
        jain_count = sum(1 for d in dishes if d.jain_friendly)
        score = round(r.rating * 20 + (10 if r.is_open else -20) + max(0, 5 - r.price_band) * 2, 1)
        data = _serialize_restaurant(r)
        data.update(
            {
                "avg_dish_price": avg_price,
                "veg_dishes": veg_count,
                "jain_dishes": jain_count,
                "transparent_rank_score": score,
            }
        )
        out.append(data)
    return sorted(out, key=lambda x: x["transparent_rank_score"], reverse=True)


def get_dietary_profile(db: Session, user_id: str) -> dict:
    p = _get_or_create_profile(db, user_id)
    return {
        "user_id": p.user_id,
        "diet": p.diet,
        "allergens": list(p.allergens or []),
        "city": p.city,
        "default_budget": p.default_budget,
        "delivery_address": p.delivery_address,
        "delivery_lat": p.delivery_lat,
        "delivery_lng": p.delivery_lng,
    }


def update_dietary_profile(db: Session, user_id: str, updates: dict) -> dict:
    p = _get_or_create_profile(db, user_id)
    for field in ("diet", "allergens", "city", "default_budget", "delivery_address", "delivery_lat", "delivery_lng"):
        if field in updates and updates[field] is not None:
            setattr(p, field, updates[field])
    db.commit()
    db.refresh(p)
    return get_dietary_profile(db, user_id)

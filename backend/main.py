"""FastAPI application for Twiggy Genie.

Serves:
- Auth endpoints (/api/auth/register, /api/auth/login, /api/auth/me)
- Dietary profile endpoints (/api/profile)
- All 15 Commerce API endpoints + bonus endpoints (/api/restaurants, /api/dishes, /api/cart, /api/eta, /api/checkout, /api/orders)
- Conversational Genie agent endpoint (/api/chat and SSE streaming /api/chat/stream)
- Health check (/health)
- Responsive frontend static files (/)
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

from agent.genie_agent import run_agent_turn
from backend import commerce_service as cs
from backend.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from backend.config import APP_NAME, CORS_ORIGINS, ENVIRONMENT
from backend.database import get_db, init_db
from backend.models import DietaryProfile, User
from backend.schemas import (
    AddToCartRequest,
    ChatRequest,
    ConfirmOrderRequest,
    DietaryProfileUpdate,
    ETARequest,
    LoginRequest,
    PrepareCheckoutRequest,
    RegisterRequest,
    TokenResponse,
    UpdateCartItemRequest,
)

init_db()

app = FastAPI(
    title=f"{APP_NAME} API",
    description="AI-powered food ordering agent backend with real MCP integration and backend-enforced guardrails.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS if ENVIRONMENT == "production" else ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Health ---
@app.get("/health")
def health():
    return {"status": "ok", "service": APP_NAME, "environment": ENVIRONMENT}


# --- Auth ---
@app.post("/api/auth/register", response_model=TokenResponse, status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=400, detail="Email is already registered.")
    user = User(email=email, name=payload.name.strip(), password_hash=hash_password(payload.password))
    db.add(user)
    db.flush()
    db.add(
        DietaryProfile(
            user_id=user.id,
            diet=(payload.diet or "veg").lower().strip(),
            allergens=[a.lower().strip() for a in payload.allergens if a.strip()],
            city=payload.city,
        )
    )
    db.commit()
    db.refresh(user)
    token = create_access_token(user.id, user.email, user.role)
    return TokenResponse(access_token=token, user_id=user.id, name=user.name, email=user.email)


@app.post("/api/auth/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")
    token = create_access_token(user.id, user.email, user.role)
    return TokenResponse(access_token=token, user_id=user.id, name=user.name, email=user.email)


@app.get("/api/auth/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "profile": cs.get_dietary_profile(db, user.id),
    }


# --- Dietary Profile ---
@app.get("/api/profile")
def get_profile(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cs.get_dietary_profile(db, user.id)


@app.put("/api/profile")
def update_profile(
    payload: DietaryProfileUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.update_dietary_profile(db, user.id, payload.model_dump(exclude_unset=True))


# --- Restaurants & Dishes (public read) ---
@app.get("/api/restaurants")
def list_restaurants(
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    query: Optional[str] = None,
    only_open: bool = False,
    min_rating: Optional[float] = None,
    max_price_band: Optional[int] = None,
    sort_by: str = "rating",
    limit: int = Query(default=20, ge=1, le=120),
    db: Session = Depends(get_db),
):
    return cs.search_restaurants(db, city, cuisine, query, only_open, min_rating, max_price_band, sort_by, limit)


@app.get("/api/restaurants/compare")
def compare_restaurants_endpoint(
    ids: str = Query(..., description="Comma-separated restaurant IDs, e.g. R001,R002"),
    db: Session = Depends(get_db),
):
    return cs.compare_restaurants(db, ids.split(","))


@app.get("/api/restaurants/{restaurant_id}")
def restaurant_details(restaurant_id: str, db: Session = Depends(get_db)):
    return cs.get_restaurant_details(db, restaurant_id)


@app.get("/api/restaurants/{restaurant_id}/menu")
def restaurant_menu(
    restaurant_id: str,
    diet: Optional[str] = None,
    exclude_allergens: Optional[str] = None,
    max_price: Optional[float] = None,
    db: Session = Depends(get_db),
):
    allergens = [a.strip() for a in exclude_allergens.split(",")] if exclude_allergens else None
    return cs.get_menu(db, restaurant_id, diet=diet, exclude_allergens=allergens, max_price=max_price)


@app.get("/api/dishes")
def list_dishes(
    query: Optional[str] = None,
    city: Optional[str] = None,
    cuisine: Optional[str] = None,
    restaurant_id: Optional[str] = None,
    only_open: bool = True,
    diet: Optional[str] = None,
    exclude_allergens: Optional[str] = None,
    max_price: Optional[float] = None,
    min_spice: Optional[int] = None,
    max_spice: Optional[int] = None,
    max_prep_minutes: Optional[int] = None,
    sort_by: str = "rating",
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    allergens = [a.strip() for a in exclude_allergens.split(",")] if exclude_allergens else None
    return cs.filter_dishes(
        db,
        query=query,
        city=city,
        cuisine=cuisine,
        restaurant_id=restaurant_id,
        only_open=only_open,
        diet=diet,
        exclude_allergens=allergens,
        max_price=max_price,
        min_spice=min_spice,
        max_spice=max_spice,
        max_prep_minutes=max_prep_minutes,
        sort_by=sort_by,
        limit=limit,
    )


# --- Cart (authenticated, user-isolated) ---
@app.get("/api/cart")
def get_cart_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cs.get_cart(db, user.id)


@app.post("/api/cart/items")
def add_to_cart_endpoint(
    payload: AddToCartRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.add_to_cart(
        db,
        user.id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        enforce_profile=payload.enforce_profile,
        max_budget=payload.max_budget,
    )


@app.put("/api/cart/items/{dish_id}")
def update_cart_item_endpoint(
    dish_id: str,
    payload: UpdateCartItemRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.update_cart_item(db, user.id, dish_id=dish_id, quantity=payload.quantity, max_budget=payload.max_budget)


@app.delete("/api/cart/items/{dish_id}")
def remove_cart_item_endpoint(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.remove_from_cart(db, user.id, dish_id=dish_id)


@app.delete("/api/cart")
def clear_cart_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cs.clear_cart(db, user.id)


@app.get("/api/cart/total")
def cart_total_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cs.calculate_cart_total(db, user.id)


# --- ETA, Checkout & Orders ---
@app.post("/api/eta")
def eta_endpoint(payload: ETARequest, db: Session = Depends(get_db)):
    return cs.estimate_delivery_eta(db, payload.restaurant_id, payload.user_lat, payload.user_lng, payload.prep_minutes)


@app.post("/api/checkout/prepare")
def prepare_checkout_endpoint(
    payload: PrepareCheckoutRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.prepare_checkout(
        db,
        user.id,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        max_budget=payload.max_budget,
    )


@app.post("/api/orders/confirm")
def confirm_order_endpoint(
    payload: ConfirmOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.confirm_order(
        db,
        user.id,
        confirmed=payload.confirmed,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        high_value_confirmed=payload.high_value_confirmed,
        idempotency_key=payload.idempotency_key,
        max_budget=payload.max_budget,
    )


@app.get("/api/orders")
def order_history_endpoint(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return cs.get_order_history(db, user.id)


@app.get("/api/orders/{order_id}")
def order_status_endpoint(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return cs.get_order_status(db, user.id, order_id)


# --- Genie Chat (JSON + SSE Streaming) ---
@app.post("/api/chat")
def chat_endpoint(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return run_agent_turn(
        db,
        user,
        payload.message,
        session_id=payload.session_id,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
    )


@app.post("/api/chat/stream")
async def chat_stream_endpoint(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    result = run_agent_turn(
        db,
        user,
        payload.message,
        session_id=payload.session_id,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
    )

    async def event_gen():
        for evt in result["tool_events"]:
            yield f"data: {json.dumps({'type': 'tool', 'tool': evt})}\n\n"
            await asyncio.sleep(0.03)
        # Stream reply text in small chunks for responsive UX
        words = result["reply"].split(" ")
        for i in range(0, len(words), 4):
            chunk = " ".join(words[i : i + 4]) + " "
            yield f"data: {json.dumps({'type': 'token', 'text': chunk})}\n\n"
            await asyncio.sleep(0.015)
        yield f"data: {json.dumps({'type': 'done', 'payload': result})}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream")


# --- Static Frontend ---
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    def index():
        return FileResponse(str(FRONTEND_DIR / "index.html"))

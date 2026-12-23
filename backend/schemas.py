"""Pydantic v2 typed schemas for Auth, Profiles, Commerce API, MCP tools, and Chat."""
from __future__ import annotations

from typing import Any, List, Optional

from pydantic import BaseModel, Field, field_validator


# --- Auth & Profile ---
class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    name: str = Field(..., min_length=1, max_length=120)
    password: str = Field(..., min_length=6, max_length=128)
    city: Optional[str] = None
    diet: str = "veg"
    allergens: List[str] = Field(default_factory=list)


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_id: str
    name: str
    email: str


class DietaryProfileUpdate(BaseModel):
    diet: Optional[str] = None
    allergens: Optional[List[str]] = None
    city: Optional[str] = None
    default_budget: Optional[float] = Field(default=None, ge=0)
    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    delivery_lng: Optional[float] = Field(default=None, ge=-180, le=180)

    @field_validator("diet")
    @classmethod
    def _validate_diet(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v_low = v.lower().strip()
        if v_low not in {"veg", "jain", "egg", "nonveg"}:
            raise ValueError("diet must be one of: veg, jain, egg, nonveg")
        return v_low


class DietaryProfileOut(BaseModel):
    user_id: str
    diet: str
    allergens: List[str]
    city: Optional[str] = None
    default_budget: Optional[float] = None
    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = None
    delivery_lng: Optional[float] = None


# --- Restaurant & Dish ---
class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    description_flagged_injection: bool = False
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: Optional[str] = None
    restaurant_city: Optional[str] = None
    restaurant_cuisine: Optional[str] = None
    restaurant_is_open: Optional[bool] = None
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: List[str]
    price: float
    prep_minutes: int
    rating: float
    match_reason: Optional[str] = None


# --- Cart ---
class CartItemOut(BaseModel):
    dish_id: str
    dish_name: str
    restaurant_id: str
    restaurant_name: str
    quantity: int
    unit_price: float
    line_total: float
    veg_type: str
    jain_friendly: bool
    allergens: List[str]
    prep_minutes: int


class CartOut(BaseModel):
    cart_id: str
    user_id: str
    items: List[CartItemOut]
    item_count: int
    subtotal: float
    delivery_fee: float
    total: float
    requires_high_value_reconfirm: bool = False
    warnings: List[str] = Field(default_factory=list)


class AddToCartRequest(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=50)
    enforce_profile: bool = True
    max_budget: Optional[float] = Field(default=None, ge=0)


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=50)
    max_budget: Optional[float] = Field(default=None, ge=0)


# --- ETA & Checkout ---
class ETARequest(BaseModel):
    restaurant_id: str
    user_lat: float = Field(..., ge=-90, le=90)
    user_lng: float = Field(..., ge=-180, le=180)
    prep_minutes: Optional[int] = Field(default=None, ge=0)


class ETAOut(BaseModel):
    restaurant_id: str
    distance_km: float
    prep_minutes: int
    travel_minutes: int
    dispatch_minutes: int
    estimated_eta_minutes: int
    speed_assumption_kmph: float
    disclaimer: str


class PrepareCheckoutRequest(BaseModel):
    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    delivery_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    max_budget: Optional[float] = Field(default=None, ge=0)


class CheckoutSummaryOut(BaseModel):
    ready: bool
    restaurant_id: Optional[str] = None
    restaurant_name: Optional[str] = None
    items: List[CartItemOut] = Field(default_factory=list)
    subtotal: float = 0.0
    delivery_fee: float = 0.0
    total: float = 0.0
    eta: Optional[ETAOut] = None
    requires_confirmation: bool = True
    requires_high_value_reconfirm: bool = False
    missing_fields: List[str] = Field(default_factory=list)
    blocking_issues: List[str] = Field(default_factory=list)
    allergen_disclaimer: str = (
        "Allergen information is sourced from the restaurant dataset and cannot guarantee "
        "zero cross-contamination in the kitchen."
    )


class ConfirmOrderRequest(BaseModel):
    confirmed: bool = False
    high_value_confirmed: bool = False
    delivery_address: str = Field(..., min_length=3, max_length=255)
    delivery_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    delivery_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    idempotency_key: Optional[str] = Field(default=None, max_length=128)
    max_budget: Optional[float] = Field(default=None, ge=0)


class OrderOut(BaseModel):
    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: Optional[str] = None
    status: str
    subtotal: float
    delivery_fee: float
    total_amount: float
    delivery_address: str
    eta_minutes: Optional[int] = None
    items: List[dict]
    created_at: str


# --- Chat ---
class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    session_id: Optional[str] = None
    delivery_address: Optional[str] = None
    delivery_lat: Optional[float] = None
    delivery_lng: Optional[float] = None


class ChatResponse(BaseModel):
    session_id: str
    reply: str
    tool_events: List[dict] = Field(default_factory=list)
    restaurants: List[dict] = Field(default_factory=list)
    dishes: List[dict] = Field(default_factory=list)
    cart: Optional[dict] = None
    checkout: Optional[dict] = None
    flags: dict[str, Any] = Field(default_factory=dict)

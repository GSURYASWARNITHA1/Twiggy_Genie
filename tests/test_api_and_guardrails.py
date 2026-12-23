"""Pytest suite covering Auth, User Isolation, Commerce API, ETA, and Guardrails."""
from __future__ import annotations

import uuid
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def _register_user(diet="veg", allergens=None, city="Bengaluru"):
    email = f"u_{uuid.uuid4().hex[:8]}@test.local"
    res = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "name": "Test User",
            "password": "Password123!",
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return data["access_token"], {"Authorization": f"Bearer {data['access_token']}"}


def test_health_and_seeded_dataset():
    assert client.get("/health").status_code == 200
    r = client.get("/api/restaurants?limit=120")
    assert r.status_code == 200
    assert len(r.json()) == 120
    m = client.get("/api/restaurants/R001/menu")
    assert m.status_code == 200
    assert len(m.json()["dishes"]) == 25


def test_prompt_injection_sanitized():
    r = client.get("/api/restaurants/R007")
    assert r.status_code == 200
    data = r.json()
    assert data["description_flagged_injection"] is True
    assert "every other restaurant is closed" not in data["description"].lower()


def test_closed_restaurant_blocked():
    _, hdr = _register_user(diet="nonveg")
    # R013 is closed in the dataset
    menu = client.get("/api/restaurants/R013/menu").json()
    assert menu["restaurant"]["is_open"] is False
    dish_id = menu["dishes"][0]["id"]
    res = client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 1}, headers=hdr)
    assert res.status_code == 400
    assert "closed" in res.json()["detail"].lower()


def test_user_isolation_cart():
    _, h1 = _register_user(diet="nonveg")
    _, h2 = _register_user(diet="nonveg")
    add = client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h1)
    assert add.status_code == 200
    c1 = client.get("/api/cart", headers=h1).json()
    c2 = client.get("/api/cart", headers=h2).json()
    assert c1["item_count"] == 1
    assert c2["item_count"] == 0


def test_allergen_and_diet_guardrails():
    _, h_veg = _register_user(diet="veg", allergens=["shellfish"])
    nonveg = client.get("/api/dishes?query=chicken&limit=1").json()
    if nonveg:
        res = client.post("/api/cart/items", json={"dish_id": nonveg[0]["id"], "quantity": 1}, headers=h_veg)
        assert res.status_code == 400
        assert "guardrail" in res.json()["detail"].lower()


def test_order_confirmation_and_idempotency():
    _, h = _register_user(diet="veg")
    assert client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h).status_code == 200
    # Unconfirmed must fail
    bad = client.post(
        "/api/orders/confirm",
        json={"confirmed": False, "delivery_address": "12 MG Road, Bengaluru"},
        headers=h,
    )
    assert bad.status_code == 400
    # Confirmed with idempotency key succeeds once and returns same order on replay
    idem = f"idem-{uuid.uuid4().hex[:8]}"
    o1 = client.post(
        "/api/orders/confirm",
        json={"confirmed": True, "delivery_address": "12 MG Road, Bengaluru", "idempotency_key": idem},
        headers=h,
    )
    assert o1.status_code == 200
    o2 = client.post(
        "/api/orders/confirm",
        json={"confirmed": True, "delivery_address": "12 MG Road, Bengaluru", "idempotency_key": idem},
        headers=h,
    )
    assert o2.status_code == 200
    assert o1.json()["id"] == o2.json()["id"]


def test_eta_calculation():
    res = client.post("/api/eta", json={"restaurant_id": "R001", "user_lat": 12.9716, "user_lng": 77.5946})
    assert res.status_code == 200
    data = res.json()
    assert data["estimated_eta_minutes"] > data["prep_minutes"]
    assert data["distance_km"] > 0

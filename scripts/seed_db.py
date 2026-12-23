"""Idempotent database seed script for Twiggy Genie.

Imports all 120 restaurants (R001-R120) and 3,000 dishes (D0001-D3000)
from the unmodified twiggy_genie_v1 dataset.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import DATASET_DIR
from backend.database import SessionLocal, init_db
from backend.models import Dish, Restaurant


def seed() -> None:
    init_db()
    rest_path = DATASET_DIR / "restaurants.json"
    dish_path = DATASET_DIR / "dishes.json"
    if not rest_path.exists() or not dish_path.exists():
        raise FileNotFoundError(f"Dataset files not found in {DATASET_DIR}")

    restaurants = json.loads(rest_path.read_text(encoding="utf-8"))
    dishes = json.loads(dish_path.read_text(encoding="utf-8"))

    db = SessionLocal()
    try:
        r_count = 0
        for r in restaurants:
            obj = Restaurant(
                id=r["id"],
                name=r["name"],
                city=r["city"],
                cuisine=r["cuisine"],
                description=r.get("description", ""),
                lat=float(r["lat"]),
                lng=float(r["lng"]),
                rating=float(r["rating"]),
                open_hours=r.get("open_hours", ""),
                is_open=bool(r.get("is_open", True)),
                price_band=int(r.get("price_band", 2)),
            )
            db.merge(obj)
            r_count += 1
        db.commit()

        d_count = 0
        for d in dishes:
            obj = Dish(
                id=d["id"],
                restaurant_id=d["restaurant_id"],
                name=d["name"],
                veg_type=d.get("veg_type", "veg"),
                jain_friendly=bool(d.get("jain_friendly", False)),
                spice_level=int(d.get("spice_level", 1)),
                allergens=list(d.get("allergens") or []),
                price=float(d["price"]),
                prep_minutes=int(d.get("prep_minutes", 20)),
                rating=float(d.get("rating", 4.0)),
            )
            db.merge(obj)
            d_count += 1
        db.commit()
        print(f"Seeded {r_count} restaurants and {d_count} dishes successfully.")
    finally:
        db.close()


if __name__ == "__main__":
    seed()

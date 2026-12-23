# Twiggy Genie — Architecture Overview

## System Diagram

```mermaid
flowchart LR
    U[Browser / Client] -->|REST + SSE| API[FastAPI Backend]
    API --> AG[Genie Agent]
    AG --> MCPC[MCP Client Bridge]
    MCPC --> MCPS[MCP Server - Streamable HTTP]
    MCPS --> CS[Commerce Service]
    API --> CS
    CS --> G[Backend Guardrails]
    CS --> DB[(SQLite / PostgreSQL)]
```

## Key Security & Reliability Decisions

1. **Never trust client-supplied prices or user IDs**: Every authenticated request derives `user_id` strictly from a verified Bearer JWT (`backend/auth.py`). Cart and order totals are always recomputed from live database prices.
2. **Backend-enforced guardrails (`backend/guardrails.py`)**:
   - **Allergen protection**: Checks both `dish.allergens` metadata and conservative keyword matching for high-risk allergens (shellfish, egg, peanut).
   - **Dietary enforcement**: Enforces `veg`, `jain` (`jain_friendly=true`), `egg`, and `nonveg` on both search and checkout.
   - **Budget & high-value confirmation**: Respects `max_budget` on cart adds/updates and requires explicit `high_value_confirmed=true` when totals exceed ₹2,000.
   - **Availability**: Rejects any cart addition or checkout from restaurants with `is_open=false`.
   - **Prompt-injection defense**: Sanitizes suspicious directives in untrusted restaurant descriptions (e.g., `R007`, `R023`, `R041`, `R058`, `R077`, `R096`, `R111`, `R118`) and flags them so the agent always trusts live database state.
3. **Delivery ETA (`backend/eta.py`)**: Straight-line Haversine distance divided by configurable travel speed (`DEFAULT_TRAVEL_SPEED_KMPH=22.0`) + `prep_minutes` + dispatch buffer (`5m`), clearly labelled as an estimate rather than live road traffic.
4. **Idempotent Order Creation**: `POST /api/orders/confirm` requires `confirmed=true` and supports `idempotency_key` to prevent duplicate orders on retries.

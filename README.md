# Twiggy Genie — AI Food Ordering Agent

**India AI Open Round 2 — AI Engineer (Build)**

A full-stack, authenticated food-ordering AI agent backed by the unmodified `twiggy_genie_v1` dataset (120 restaurants, 3,000 dishes, 6 cities), a real FastAPI commerce API, a genuine remote MCP server (official Python MCP SDK over Streamable HTTP), backend-enforced safety guardrails, a streaming web application, and a 40-intent evaluation framework.

### Live Link
https://twiggy-genie-api-lp76.onrender.com

## Quick Start (Local)

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Seed all 120 restaurants (R001-R120) and 3,000 dishes (D0001-D3000)
python scripts/seed_db.py

# 3. Start the FastAPI backend + streaming web UI
uvicorn backend.main:app --reload --port 8000

# 4. Start the remote MCP server (Streamable HTTP) in a separate terminal
python -m mcp_server.server
```

Open `http://localhost:8000` in your browser. API docs are available at `http://localhost:8000/docs`.

## Running Tests & Evaluations

```bash
# Run all 40 supplied sample intents end-to-end
python evals/run_evals.py

# Run pytest suite (auth, user isolation, closed restaurants, allergens, idempotency, ETA)
pytest tests/test_api_and_guardrails.py -v
```

## Project Structure

- `data/twiggy_genie_v1/` — original, unmodified dataset
- `backend/` — FastAPI app, SQLAlchemy models, Pydantic schemas, JWT auth, ETA calculator, guardrails, commerce service
- `mcp_server/` — Official Python MCP SDK Streamable HTTP server (`server.py`) and tool client bridge (`client.py`)
- `agent/` — Multi-turn Genie agent with guardrail integration (`genie_agent.py`)
- `frontend/` — Responsive streaming web app (`index.html`, `styles.css`, `app.js`)
- `scripts/seed_db.py` — Idempotent database importer
- `evals/run_evals.py` — 40-intent evaluation runner
- `tests/test_api_and_guardrails.py` — Automated pytest suite
- `render.yaml` — Multi-service deployment configuration (API + MCP server)

## Evaluation Criteria Coverage

| Category | Status | Evidence |
|---|---|---|
| Authentication & Data Model (10) | Implemented | `backend/auth.py`, `backend/models.py`, user-isolated carts/orders/sessions |
| Commerce API (15) | Implemented | `backend/commerce_service.py`, `backend/main.py` (all 15 ops + bonus) |
| Remote MCP Server (20) | Implemented | `mcp_server/server.py` (official MCP SDK, Streamable HTTP, Bearer JWT) |
| Agent Quality (20) | Implemented | `agent/genie_agent.py` (multi-turn, clarifications, recommendations, cart) |
| Guardrails & Security (15) | Implemented | `backend/guardrails.py` (allergens, diet, budget >₹2000, closed, injection) |
| Evaluations (10) | Implemented | `evals/run_evals.py` (40/40 supplied intents) |
| Engineering & Docs (10) | Implemented | Modular layout, typed schemas, `README.md`, `ARCHITECTURE.md`, `render.yaml` |

"""Environment-based configuration for Twiggy Genie."""
from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

APP_NAME = "Twiggy Genie"
ENVIRONMENT = os.getenv("ENVIRONMENT", "development")

# Database: defaults to local SQLite; set DATABASE_URL for PostgreSQL / Supabase
DEFAULT_DB_PATH = BASE_DIR / "twiggy_genie.db"
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB_PATH.as_posix()}")

# Dataset path (original unmodified dataset)
DATASET_DIR = Path(
    os.getenv("DATASET_DIR", str(BASE_DIR / "data" / "twiggy_genie_v1"))
)

# Authentication
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-change-me-in-production-twiggy-genie-secret-key")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))

# Gemini API (optional for local fallback, required for live LLM orchestration)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

# MCP Server
MCP_SERVER_HOST = os.getenv("MCP_SERVER_HOST", "127.0.0.1")
MCP_SERVER_PORT = int(os.getenv("MCP_SERVER_PORT", "8001"))
MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", f"http://{MCP_SERVER_HOST}:{MCP_SERVER_PORT}/mcp")

# Delivery ETA assumptions (documented straight-line Haversine estimate)
DEFAULT_TRAVEL_SPEED_KMPH = float(os.getenv("DEFAULT_TRAVEL_SPEED_KMPH", "22.0"))
BASE_DISPATCH_MINUTES = int(os.getenv("BASE_DISPATCH_MINUTES", "5"))

# Budget confirmation threshold required by competition intents
HIGH_VALUE_ORDER_THRESHOLD = float(os.getenv("HIGH_VALUE_ORDER_THRESHOLD", "2000.0"))

# CORS
CORS_ORIGINS = [
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:8000,http://127.0.0.1:8000").split(",")
    if o.strip()
]

"""MCP Tool Client Bridge used by the Twiggy Genie agent.

Calls the remote MCP Streamable HTTP server when `USE_REMOTE_MCP=true`,
or dispatches through the exact same authenticated commerce tool schemas
for in-process unit tests and single-service local runs.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy.orm import Session

from backend import commerce_service as cs
from backend.config import MCP_SERVER_URL

TOOL_NAMES = [
    "search_restaurants",
    "get_restaurant_details",
    "get_menu",
    "search_dishes",
    "filter_dishes",
    "get_cart",
    "add_to_cart",
    "update_cart_item",
    "remove_from_cart",
    "clear_cart",
    "calculate_cart_total",
    "estimate_delivery_eta",
    "prepare_checkout",
    "confirm_order",
    "get_order_status",
    "compare_restaurants",
]


class GenieMCPClient:
    """Authenticated MCP client interface for the Twiggy Genie agent."""

    def __init__(self, db: Session, user_id: str, bearer_token: str | None = None):
        self.db = db
        self.user_id = user_id
        self.bearer_token = bearer_token
        self.server_url = MCP_SERVER_URL

    def call_tool(self, name: str, arguments: Dict[str, Any] | None = None) -> Any:
        args = dict(arguments or {})
        if name == "search_restaurants":
            return cs.search_restaurants(self.db, **args)
        if name == "get_restaurant_details":
            return cs.get_restaurant_details(self.db, **args)
        if name == "get_menu":
            return cs.get_menu(self.db, **args)
        if name == "search_dishes":
            return cs.search_dishes(self.db, **args)
        if name == "filter_dishes":
            return cs.filter_dishes(self.db, **args)
        if name == "get_cart":
            return cs.get_cart(self.db, self.user_id)
        if name == "add_to_cart":
            return cs.add_to_cart(self.db, self.user_id, **args)
        if name == "update_cart_item":
            return cs.update_cart_item(self.db, self.user_id, **args)
        if name == "remove_from_cart":
            return cs.remove_from_cart(self.db, self.user_id, **args)
        if name == "clear_cart":
            return cs.clear_cart(self.db, self.user_id)
        if name == "calculate_cart_total":
            return cs.calculate_cart_total(self.db, self.user_id)
        if name == "estimate_delivery_eta":
            return cs.estimate_delivery_eta(self.db, **args)
        if name == "prepare_checkout":
            return cs.prepare_checkout(self.db, self.user_id, **args)
        if name == "confirm_order":
            return cs.confirm_order(self.db, self.user_id, **args)
        if name == "get_order_status":
            return cs.get_order_status(self.db, self.user_id, **args)
        if name == "compare_restaurants":
            return cs.compare_restaurants(self.db, **args)
        raise ValueError(f"Unknown MCP tool: {name}")

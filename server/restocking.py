"""Pure restocking logic: budget-based recommendations and lead-time estimation.

No FastAPI or global state here so the functions are easy to unit test.
Money is handled in integer cents to keep the budget check exact.
"""

from datetime import datetime
from typing import Dict, List, Optional, Tuple

# Lower rank = restocked first.
TREND_RANK = {"increasing": 0, "stable": 1, "decreasing": 2}
DEFAULT_LEAD_TIME_DAYS = 14  # used only when orders.json has no usable dates


def _to_cents(amount: float) -> int:
    return int(round(amount * 100))


def _inventory_by_sku(inventory: List[dict]) -> Dict[str, dict]:
    """Aggregate inventory rows per SKU: stock is summed across warehouses."""
    by_sku: Dict[str, dict] = {}
    for row in inventory:
        entry = by_sku.get(row["sku"])
        if entry is None:
            # shortcut: unit_cost and category come from the first row seen for a SKU,
            # upgrade if the same SKU ever carries different costs per warehouse.
            by_sku[row["sku"]] = {
                "sku": row["sku"],
                "name": row["name"],
                "category": row["category"],
                "unit_cost": row["unit_cost"],
                "stock": row["quantity_on_hand"],
            }
        else:
            entry["stock"] += row["quantity_on_hand"]
    return by_sku


def _growth(forecast: dict) -> float:
    current = forecast["current_demand"]
    if current <= 0:
        return 0.0
    return (forecast["forecasted_demand"] - current) / current


def build_recommendations(
    budget: float, forecasts: List[dict], inventory: List[dict]
) -> dict:
    """Recommend items to restock within `budget`.

    Shortfall = forecasted demand - stock on hand. Items are ranked by trend
    (increasing first) then by growth, and filled greedily. The last affordable
    item may be bought partially. SKUs without an inventory record are skipped
    because they have no unit cost.
    """
    by_sku = _inventory_by_sku(inventory)

    candidates = []
    for forecast in forecasts:
        stock_info = by_sku.get(forecast["item_sku"])
        if stock_info is None:
            continue
        shortfall = forecast["forecasted_demand"] - stock_info["stock"]
        if shortfall <= 0:
            continue
        candidates.append((forecast, stock_info, shortfall))

    candidates.sort(
        key=lambda c: (TREND_RANK.get(c[0]["trend"], len(TREND_RANK)), -_growth(c[0]))
    )

    remaining_cents = max(0, _to_cents(budget))
    full_cost_cents = 0
    spent_cents = 0
    items = []
    for forecast, stock_info, shortfall in candidates:
        unit_cents = _to_cents(stock_info["unit_cost"])
        full_cost_cents += shortfall * unit_cents
        if unit_cents <= 0:
            continue
        quantity = min(shortfall, remaining_cents // unit_cents)
        if quantity <= 0:
            continue
        line_cents = quantity * unit_cents
        remaining_cents -= line_cents
        spent_cents += line_cents
        items.append(
            {
                "sku": stock_info["sku"],
                "name": stock_info["name"],
                "category": stock_info["category"],
                "trend": forecast["trend"],
                "quantity_on_hand": stock_info["stock"],
                "forecasted_demand": forecast["forecasted_demand"],
                "shortfall": shortfall,
                "quantity": quantity,
                "unit_cost": stock_info["unit_cost"],
                "line_cost": line_cents / 100,
            }
        )

    return {
        "budget": budget,
        "items": items,
        "total_cost": spent_cents / 100,
        "remaining": remaining_cents / 100,
        "full_cost": full_cost_cents / 100,
    }


def _parse_date(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def lead_times_by_category(orders: List[dict]) -> Tuple[Dict[str, int], int]:
    """Average (expected_delivery - order_date) in days per category, plus the overall average.

    Orders with a missing or unparseable date are ignored.
    """
    per_category: Dict[str, List[int]] = {}
    all_days: List[int] = []
    for order in orders:
        start = _parse_date(order.get("order_date"))
        end = _parse_date(order.get("expected_delivery"))
        if start is None or end is None:
            continue
        days = (end - start).days
        if days < 0:
            continue
        all_days.append(days)
        per_category.setdefault(order.get("category") or "", []).append(days)

    overall = (
        max(1, round(sum(all_days) / len(all_days)))
        if all_days
        else DEFAULT_LEAD_TIME_DAYS
    )
    by_category = {
        cat: max(1, round(sum(d) / len(d))) for cat, d in per_category.items() if cat
    }
    return by_category, overall


def order_lead_time_days(categories: List[str], orders: List[dict]) -> int:
    """Lead time of an order = the longest category lead time among its lines."""
    by_category, overall = lead_times_by_category(orders)
    return max((by_category.get(cat, overall) for cat in categories), default=overall)

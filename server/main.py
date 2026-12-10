from datetime import date, datetime, timedelta
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from typing import Annotated, List, Literal, Optional
from pydantic import BaseModel, Field, StringConstraints, field_validator
from mock_data import (
    tasks,
    task_id_counter,
    inventory_items,
    orders,
    demand_forecasts,
    backlog_items,
    spending_summary,
    monthly_spending,
    category_spending,
    recent_transactions,
    purchase_orders,
    restocking_orders,
)
from restocking import build_recommendations, order_lead_time_days

app = FastAPI(title="Factory Inventory Management System")


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """Return 422 without echoing the rejected input.

    The default handler includes the raw value; for inf/nan that value is not
    JSON-serializable, so rejecting it would itself crash with a 500.
    """
    errors = [
        {k: v for k, v in e.items() if k not in ("input", "ctx")} for e in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": errors})


# Quarter mapping for date filtering
QUARTER_MAP = {
    "Q1-2025": ["2025-01", "2025-02", "2025-03"],
    "Q2-2025": ["2025-04", "2025-05", "2025-06"],
    "Q3-2025": ["2025-07", "2025-08", "2025-09"],
    "Q4-2025": ["2025-10", "2025-11", "2025-12"],
}


def filter_by_month(items: list, month: Optional[str]) -> list:
    """Filter items by month/quarter based on order_date field"""
    if not month or month == "all":
        return items

    # Compare against the YYYY-MM prefix only: the old substring test matched
    # anywhere in the date, so a short value like "01" or "-0" matched far too much.
    if month.startswith("Q"):
        if month not in QUARTER_MAP:
            return items
        months = QUARTER_MAP[month]
        return [i for i in items if str(i.get("order_date", ""))[:7] in months]

    return [i for i in items if str(i.get("order_date", ""))[:7] == month]


def apply_filters(
    items: list,
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
) -> list:
    """Apply common filters to a list of items"""
    filtered = items

    if warehouse and warehouse != "all":
        filtered = [item for item in filtered if item.get("warehouse") == warehouse]

    if category and category != "all":
        filtered = [
            item
            for item in filtered
            if item.get("category", "").lower() == category.lower()
        ]

    if status and status != "all":
        filtered = [
            item
            for item in filtered
            if item.get("status", "").lower() == status.lower()
        ]

    return filtered


# CORS middleware
app.add_middleware(
    CORSMiddleware,
    # Only the dev frontend may call the API from a browser. No cookies are used,
    # so credentials stay off (wildcard + credentials let any site read the API).
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],
)
# Reject unexpected Host headers (DNS rebinding). "testserver" is the TestClient host.
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", "testserver"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Basic hardening headers on every API response."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


# Data models
class InventoryItem(BaseModel):
    id: str
    sku: str
    name: str
    category: str
    warehouse: str
    quantity_on_hand: int
    reorder_point: int
    unit_cost: float
    location: str
    last_updated: str


class Order(BaseModel):
    id: str
    order_number: str
    customer: str
    items: List[dict]
    status: str
    order_date: str
    expected_delivery: str
    total_value: float
    actual_delivery: Optional[str] = None
    warehouse: Optional[str] = None
    category: Optional[str] = None


class DemandForecast(BaseModel):
    id: str
    item_sku: str
    item_name: str
    current_demand: int
    forecasted_demand: int
    trend: str
    period: str


class BacklogItem(BaseModel):
    id: str
    order_id: str
    item_sku: str
    item_name: str
    quantity_needed: int
    quantity_available: int
    days_delayed: int
    priority: str
    has_purchase_order: Optional[bool] = False


class PurchaseOrder(BaseModel):
    id: str
    backlog_item_id: str
    supplier_name: str
    quantity: int
    unit_cost: float
    expected_delivery_date: str
    status: str
    created_date: str
    notes: Optional[str] = None


def normalize_iso_date(value: str) -> str:
    """Reject anything that is not a real calendar date and return it as YYYY-MM-DD"""
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ValueError("must be a valid ISO date (YYYY-MM-DD)")


# Upper bounds on client-supplied numbers: keeps cents arithmetic finite
MAX_AMOUNT = 1_000_000_000
MAX_QUANTITY = 1_000_000


class CreatePurchaseOrderRequest(BaseModel):
    backlog_item_id: str
    # Stripped so a whitespace-only supplier is rejected server-side, like task titles
    supplier_name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    quantity: int = Field(gt=0, le=MAX_QUANTITY)
    # allow_inf_nan=False: inf would pass ge=0 and later crash serialization (500)
    unit_cost: float = Field(ge=0, le=MAX_AMOUNT, allow_inf_nan=False)
    expected_delivery_date: str
    # Size cap: in-memory storage must not grow with arbitrarily large bodies
    notes: Optional[Annotated[str, StringConstraints(max_length=2000)]] = None

    @field_validator("expected_delivery_date")
    @classmethod
    def check_delivery_date(cls, value: str) -> str:
        return normalize_iso_date(value)


class Task(BaseModel):
    id: str
    title: str
    priority: Literal["high", "medium", "low"]
    dueDate: str
    status: Literal["pending", "completed"]


class CreateTaskRequest(BaseModel):
    # Stripped before the length check so a whitespace-only title is rejected
    title: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    priority: Literal["high", "medium", "low"]
    dueDate: str

    @field_validator("dueDate")
    @classmethod
    def check_due_date(cls, value: str) -> str:
        return normalize_iso_date(value)


class RestockingLine(BaseModel):
    sku: str
    quantity: int = Field(gt=0, le=MAX_QUANTITY)


class CreateRestockingOrderRequest(BaseModel):
    items: List[RestockingLine] = Field(min_length=1, max_length=100)
    budget: float = Field(ge=0, le=MAX_AMOUNT, allow_inf_nan=False)


class RestockingOrderLine(BaseModel):
    sku: str
    name: str
    category: str
    quantity: int
    unit_cost: float
    line_cost: float


class RestockingOrder(BaseModel):
    id: str
    status: str
    submitted_at: str
    budget: float
    items: List[RestockingOrderLine]
    total_cost: float
    lead_time_days: int
    expected_delivery: str


# API endpoints
@app.get("/")
def root():
    return {"message": "Factory Inventory Management System API", "version": "1.0.0"}


@app.get("/api/inventory", response_model=List[InventoryItem])
def get_inventory(warehouse: Optional[str] = None, category: Optional[str] = None):
    """Get all inventory items with optional filtering"""
    return apply_filters(inventory_items, warehouse, category)


@app.get("/api/inventory/{item_id}", response_model=InventoryItem)
def get_inventory_item(item_id: str):
    """Get a specific inventory item"""
    item = next((item for item in inventory_items if item["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@app.get("/api/orders", response_model=List[Order])
def get_orders(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None,
):
    """Get all orders with optional filtering"""
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)
    return filtered_orders


@app.get("/api/orders/{order_id}", response_model=Order)
def get_order(order_id: str):
    """Get a specific order"""
    order = next((order for order in orders if order["id"] == order_id), None)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found")
    return order


@app.get("/api/demand", response_model=List[DemandForecast])
def get_demand_forecasts():
    """Get demand forecasts"""
    return demand_forecasts


@app.get("/api/backlog", response_model=List[BacklogItem])
def get_backlog():
    """Get backlog items with purchase order status"""
    # Add has_purchase_order flag to each backlog item
    result = []
    for item in backlog_items:
        item_dict = dict(item)
        # Check if this backlog item has a purchase order
        has_po = any(po["backlog_item_id"] == item["id"] for po in purchase_orders)
        item_dict["has_purchase_order"] = has_po
        result.append(item_dict)
    return result


@app.get("/api/dashboard/summary")
def get_dashboard_summary(
    warehouse: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = None,
    month: Optional[str] = None,
):
    """Get summary statistics for dashboard with optional filtering"""
    # Filter inventory
    filtered_inventory = apply_filters(inventory_items, warehouse, category)

    # Filter orders
    filtered_orders = apply_filters(orders, warehouse, category, status)
    filtered_orders = filter_by_month(filtered_orders, month)

    total_inventory_value = sum(
        item["quantity_on_hand"] * item["unit_cost"] for item in filtered_inventory
    )
    low_stock_items = len(
        [
            item
            for item in filtered_inventory
            if item["quantity_on_hand"] <= item["reorder_point"]
        ]
    )
    pending_orders = len(
        [
            order
            for order in filtered_orders
            if order["status"] in ["Processing", "Backordered"]
        ]
    )
    total_backlog_items = len(backlog_items)

    return {
        "total_inventory_value": round(total_inventory_value, 2),
        "low_stock_items": low_stock_items,
        "pending_orders": pending_orders,
        "total_backlog_items": total_backlog_items,
        "total_orders_value": sum(order["total_value"] for order in filtered_orders),
    }


@app.get("/api/spending/summary")
def get_spending_summary():
    """Get spending summary statistics"""
    return spending_summary


@app.get("/api/spending/monthly")
def get_monthly_spending():
    """Get monthly spending breakdown"""
    return monthly_spending


@app.get("/api/spending/categories")
def get_category_spending():
    """Get spending by category"""
    return category_spending


@app.get("/api/spending/transactions")
def get_recent_transactions():
    """Get recent transactions"""
    return recent_transactions


@app.get("/api/reports/quarterly")
def get_quarterly_reports():
    """Get quarterly performance reports"""
    # Calculate quarterly statistics from orders
    quarters = {}

    for order in orders:
        order_date = order.get("order_date", "")
        # Determine quarter
        if (
            "2025-01" in order_date
            or "2025-02" in order_date
            or "2025-03" in order_date
        ):
            quarter = "Q1-2025"
        elif (
            "2025-04" in order_date
            or "2025-05" in order_date
            or "2025-06" in order_date
        ):
            quarter = "Q2-2025"
        elif (
            "2025-07" in order_date
            or "2025-08" in order_date
            or "2025-09" in order_date
        ):
            quarter = "Q3-2025"
        elif (
            "2025-10" in order_date
            or "2025-11" in order_date
            or "2025-12" in order_date
        ):
            quarter = "Q4-2025"
        else:
            continue

        if quarter not in quarters:
            quarters[quarter] = {
                "quarter": quarter,
                "total_orders": 0,
                "total_revenue": 0,
                "delivered_orders": 0,
                "avg_order_value": 0,
            }

        quarters[quarter]["total_orders"] += 1
        quarters[quarter]["total_revenue"] += order.get("total_value", 0)
        if order.get("status") == "Delivered":
            quarters[quarter]["delivered_orders"] += 1

    # Calculate averages and fulfillment rate
    result = []
    for q, data in quarters.items():
        if data["total_orders"] > 0:
            data["avg_order_value"] = round(
                data["total_revenue"] / data["total_orders"], 2
            )
            data["fulfillment_rate"] = round(
                (data["delivered_orders"] / data["total_orders"]) * 100, 1
            )
        result.append(data)

    # Sort by quarter
    result.sort(key=lambda x: x["quarter"])
    return result


@app.get("/api/reports/monthly-trends")
def get_monthly_trends():
    """Get month-over-month trends"""
    months = {}

    for order in orders:
        order_date = order.get("order_date", "")
        if not order_date:
            continue

        # Extract month (format: YYYY-MM-DD)
        month = order_date[:7]  # Gets YYYY-MM

        if month not in months:
            months[month] = {
                "month": month,
                "order_count": 0,
                "revenue": 0,
                "delivered_count": 0,
            }

        months[month]["order_count"] += 1
        months[month]["revenue"] += order.get("total_value", 0)
        if order.get("status") == "Delivered":
            months[month]["delivered_count"] += 1

    # Convert to list and sort
    result = list(months.values())
    result.sort(key=lambda x: x["month"])
    return result


@app.get("/api/restocking/recommendations")
def get_restocking_recommendations(
    budget: float = Query(0, ge=0, le=MAX_AMOUNT, allow_inf_nan=False),
):
    """Recommend items to restock from the demand forecasts within the given budget"""
    return build_recommendations(budget, demand_forecasts, inventory_items)


@app.post("/api/restocking/orders", response_model=RestockingOrder, status_code=201)
def create_restocking_order(request: CreateRestockingOrderRequest):
    """Submit a restocking order. Costs are recomputed from inventory, never taken from the client."""
    inventory_by_sku = {}
    for row in inventory_items:
        inventory_by_sku.setdefault(row["sku"], row)

    quantities = {}
    for line in request.items:
        if line.sku not in inventory_by_sku:
            raise HTTPException(status_code=404, detail=f"SKU {line.sku} not found")
        quantities[line.sku] = quantities.get(line.sku, 0) + line.quantity

    lines = []
    total_cents = 0
    for sku, quantity in quantities.items():
        row = inventory_by_sku[sku]
        line_cents = quantity * round(row["unit_cost"] * 100)
        total_cents += line_cents
        lines.append(
            {
                "sku": sku,
                "name": row["name"],
                "category": row["category"],
                "quantity": quantity,
                "unit_cost": row["unit_cost"],
                "line_cost": line_cents / 100,
            }
        )

    if total_cents > round(request.budget * 100):
        raise HTTPException(status_code=422, detail="Order total exceeds the budget")

    submitted_at = datetime.now().replace(microsecond=0)
    lead_time_days = order_lead_time_days([line["category"] for line in lines], orders)
    order = {
        "id": f"RST-{len(restocking_orders) + 1:04d}",
        "status": "Submitted",
        "submitted_at": submitted_at.isoformat(),
        "budget": request.budget,
        "items": lines,
        "total_cost": total_cents / 100,
        "lead_time_days": lead_time_days,
        "expected_delivery": (submitted_at + timedelta(days=lead_time_days))
        .date()
        .isoformat(),
    }
    restocking_orders.append(order)
    return order


@app.get("/api/restocking/orders", response_model=List[RestockingOrder])
def get_restocking_orders():
    """Get submitted restocking orders, most recent first"""
    return list(reversed(restocking_orders))


def find_task(task_id: str) -> dict:
    task = next((task for task in tasks if task["id"] == task_id), None)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return task


@app.get("/api/tasks", response_model=List[Task])
def get_tasks():
    """Get all tasks"""
    return tasks


@app.post("/api/tasks", response_model=Task, status_code=201)
def create_task(request: CreateTaskRequest):
    """Create a pending task"""
    task = {
        # A counter, not len+1, so ids stay unique after deletions
        "id": f"task-{next(task_id_counter)}",
        "title": request.title,
        "priority": request.priority,
        "dueDate": request.dueDate,
        "status": "pending",
    }
    tasks.append(task)
    return task


@app.patch("/api/tasks/{task_id}", response_model=Task)
def toggle_task(task_id: str):
    """Toggle a task between pending and completed"""
    task = find_task(task_id)
    task["status"] = "pending" if task["status"] == "completed" else "completed"
    return task


@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: str):
    """Delete a task"""
    task = find_task(task_id)
    tasks.remove(task)
    return {"id": task_id, "deleted": True}


def next_purchase_order_id() -> str:
    """Next PO-0001 style id. Uses max+1 rather than len+1 so ids stay unique if the list has gaps."""
    numbers = [
        int(po["id"][3:])
        for po in purchase_orders
        if po["id"].startswith("PO-") and po["id"][3:].isdigit()
    ]
    return f"PO-{max(numbers, default=0) + 1:04d}"


def find_purchase_order(backlog_item_id: str) -> Optional[dict]:
    return next(
        (po for po in purchase_orders if po["backlog_item_id"] == backlog_item_id),
        None,
    )


@app.post("/api/purchase-orders", response_model=PurchaseOrder, status_code=201)
def create_purchase_order(request: CreatePurchaseOrderRequest):
    """Create a purchase order for a backlog item (one per item)"""
    if not any(item["id"] == request.backlog_item_id for item in backlog_items):
        raise HTTPException(
            status_code=404,
            detail=f"Backlog item {request.backlog_item_id} not found",
        )
    if find_purchase_order(request.backlog_item_id):
        raise HTTPException(
            status_code=409,
            detail=f"Backlog item {request.backlog_item_id} already has a purchase order",
        )

    purchase_order = {
        "id": next_purchase_order_id(),
        "backlog_item_id": request.backlog_item_id,
        "supplier_name": request.supplier_name,
        "quantity": request.quantity,
        "unit_cost": request.unit_cost,
        "expected_delivery_date": request.expected_delivery_date,
        "status": "Pending",
        "created_date": date.today().isoformat(),
        "notes": request.notes,
    }
    # Append in place: main.py and mock_data share this list object
    purchase_orders.append(purchase_order)
    return purchase_order


@app.get("/api/purchase-orders/{backlog_item_id}", response_model=PurchaseOrder)
def get_purchase_order(backlog_item_id: str):
    """Get the purchase order of a backlog item (keyed by backlog item id, not PO id)"""
    purchase_order = find_purchase_order(backlog_item_id)
    if not purchase_order:
        raise HTTPException(
            status_code=404,
            detail=f"No purchase order for backlog item {backlog_item_id}",
        )
    return purchase_order


if __name__ == "__main__":
    import uvicorn

    # Loopback only: the API has no authentication, so it must not listen on the LAN
    uvicorn.run(app, host="127.0.0.1", port=8001)

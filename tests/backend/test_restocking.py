"""
Tests for the restocking API endpoints and the pure restocking logic.
"""

import pytest

from mock_data import restocking_orders
from restocking import build_recommendations, order_lead_time_days


@pytest.fixture(autouse=True)
def clear_restocking_orders():
    """Submitted orders live in a module-level list: isolate each test."""
    restocking_orders.clear()
    yield
    restocking_orders.clear()


class TestRestockingRecommendations:
    """Test suite for GET /api/restocking/recommendations."""

    def test_zero_budget_returns_no_items(self, client):
        """Test that a zero budget recommends nothing."""
        response = client.get("/api/restocking/recommendations?budget=0")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total_cost"] == 0
        assert data["full_cost"] > 0

    @pytest.mark.parametrize("budget", [1, 500, 5000, 20000, 1000000])
    def test_total_cost_never_exceeds_budget(self, client, budget):
        """Test that the recommended total stays within the budget."""
        data = client.get(f"/api/restocking/recommendations?budget={budget}").json()

        assert data["total_cost"] <= budget
        assert abs(data["total_cost"] + data["remaining"] - budget) < 0.01

    def test_huge_budget_recommends_full_shortfall(self, client):
        """Test that an unlimited budget covers the full shortfall cost."""
        data = client.get("/api/restocking/recommendations?budget=1000000").json()

        assert abs(data["total_cost"] - data["full_cost"]) < 0.01
        for item in data["items"]:
            assert item["quantity"] == item["shortfall"]

    def test_items_have_expected_structure(self, client):
        """Test that each recommended item has the documented fields."""
        data = client.get("/api/restocking/recommendations?budget=1000000").json()
        assert len(data["items"]) > 0

        for item in data["items"]:
            for field in (
                "sku",
                "name",
                "category",
                "trend",
                "quantity",
                "unit_cost",
                "line_cost",
            ):
                assert field in item
            assert item["quantity"] > 0
            assert abs(item["line_cost"] - item["quantity"] * item["unit_cost"]) < 0.01

    def test_negative_budget_is_rejected(self, client):
        """Test that a negative budget fails validation."""
        response = client.get("/api/restocking/recommendations?budget=-5")
        assert response.status_code == 422


class TestRestockingOrders:
    """Test suite for POST and GET /api/restocking/orders."""

    def _valid_payload(self, client, budget=1000000):
        item = client.get(f"/api/restocking/recommendations?budget={budget}").json()[
            "items"
        ][0]
        return {"items": [{"sku": item["sku"], "quantity": 1}], "budget": budget}, item

    def test_create_order_returns_201_with_lead_time(self, client):
        """Test that a valid order is created with a delivery lead time."""
        payload, item = self._valid_payload(client)
        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["id"].startswith("RST-")
        assert order["status"] == "Submitted"
        assert order["lead_time_days"] >= 1
        assert "T" in order["submitted_at"]
        assert len(order["expected_delivery"]) == 10  # YYYY-MM-DD
        assert abs(order["total_cost"] - item["unit_cost"]) < 0.01

    def test_client_cannot_override_unit_cost(self, client):
        """Test that unit costs come from inventory, not the request body."""
        payload, item = self._valid_payload(client)
        payload["items"][0]["unit_cost"] = 0.01

        order = client.post("/api/restocking/orders", json=payload).json()
        assert order["items"][0]["unit_cost"] == item["unit_cost"]

    def test_unknown_sku_returns_404(self, client):
        """Test that an unknown SKU is rejected."""
        response = client.post(
            "/api/restocking/orders",
            json={"items": [{"sku": "NOPE-999", "quantity": 1}], "budget": 1000},
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_empty_items_returns_422(self, client):
        """Test that an order without items is rejected."""
        response = client.post(
            "/api/restocking/orders", json={"items": [], "budget": 1000}
        )
        assert response.status_code == 422

    def test_non_positive_quantity_returns_422(self, client):
        """Test that a zero quantity is rejected."""
        payload, _ = self._valid_payload(client)
        payload["items"][0]["quantity"] = 0
        assert client.post("/api/restocking/orders", json=payload).status_code == 422

    def test_total_above_budget_returns_422(self, client):
        """Test that an order costing more than its budget is rejected."""
        payload, _ = self._valid_payload(client)
        payload["items"][0]["quantity"] = 100000
        payload["budget"] = 1
        response = client.post("/api/restocking/orders", json=payload)
        assert response.status_code == 422
        assert "budget" in response.json()["detail"].lower()
        assert restocking_orders == []

    def test_duplicate_skus_are_merged(self, client):
        """Test that repeated SKUs become a single line with summed quantity."""
        payload, item = self._valid_payload(client)
        payload["items"] = [
            {"sku": item["sku"], "quantity": 2},
            {"sku": item["sku"], "quantity": 3},
        ]

        order = client.post("/api/restocking/orders", json=payload).json()
        assert len(order["items"]) == 1
        assert order["items"][0]["quantity"] == 5

    def test_submitted_orders_listed_most_recent_first(self, client):
        """Test that GET returns submitted orders, newest first."""
        payload, _ = self._valid_payload(client)
        first = client.post("/api/restocking/orders", json=payload).json()
        second = client.post("/api/restocking/orders", json=payload).json()

        listed = client.get("/api/restocking/orders").json()
        assert [o["id"] for o in listed] == [second["id"], first["id"]]

    def test_no_orders_returns_empty_list(self, client):
        """Test that GET returns an empty list before any submission."""
        assert client.get("/api/restocking/orders").json() == []


class TestRestockingLogic:
    """Unit tests for the pure functions in restocking.py."""

    @staticmethod
    def _inventory(sku, stock, cost, category="Sensors", warehouse="Tokyo"):
        return {
            "sku": sku,
            "name": sku,
            "category": category,
            "warehouse": warehouse,
            "quantity_on_hand": stock,
            "unit_cost": cost,
        }

    @staticmethod
    def _forecast(sku, current, forecast, trend):
        return {
            "item_sku": sku,
            "current_demand": current,
            "forecasted_demand": forecast,
            "trend": trend,
        }

    def test_increasing_trend_is_restocked_before_stable(self):
        """Test that trend priority beats list order."""
        forecasts = [
            self._forecast("S", 100, 101, "stable"),
            self._forecast("I", 100, 150, "increasing"),
        ]
        inventory = [self._inventory("S", 0, 1.0), self._inventory("I", 0, 1.0)]

        result = build_recommendations(1000, forecasts, inventory)
        assert [i["sku"] for i in result["items"]] == ["I", "S"]

    def test_stock_covering_forecast_is_not_recommended(self):
        """Test that items with no shortfall are skipped."""
        forecasts = [self._forecast("A", 100, 150, "increasing")]
        inventory = [self._inventory("A", 200, 1.0)]

        assert build_recommendations(1000, forecasts, inventory)["items"] == []

    def test_stock_is_summed_across_warehouses(self):
        """Test that the same SKU in two warehouses counts both stocks."""
        forecasts = [self._forecast("A", 100, 150, "increasing")]
        inventory = [
            self._inventory("A", 100, 1.0, warehouse="Tokyo"),
            self._inventory("A", 30, 1.0, warehouse="London"),
        ]

        item = build_recommendations(1000, forecasts, inventory)["items"][0]
        assert item["shortfall"] == 20

    def test_last_item_is_bought_partially_when_budget_runs_out(self):
        """Test that quantity is capped by what the remaining budget affords."""
        forecasts = [self._forecast("A", 100, 200, "increasing")]
        inventory = [self._inventory("A", 0, 10.0)]

        result = build_recommendations(95, forecasts, inventory)
        assert result["items"][0]["quantity"] == 9
        assert result["total_cost"] == 90
        assert result["remaining"] == 5

    def test_sku_without_inventory_is_skipped(self):
        """Test that a forecast with no inventory record is ignored."""
        forecasts = [self._forecast("GHOST", 100, 200, "increasing")]
        assert build_recommendations(1000, forecasts, [])["items"] == []

    def test_lead_time_is_longest_category_average(self):
        """Test that an order takes the longest lead time among its categories."""
        orders = [
            {
                "category": "Sensors",
                "order_date": "2025-01-01T00:00:00",
                "expected_delivery": "2025-01-06T00:00:00",
            },
            {
                "category": "Controllers",
                "order_date": "2025-01-01T00:00:00",
                "expected_delivery": "2025-01-21T00:00:00",
            },
        ]
        assert order_lead_time_days(["Sensors"], orders) == 5
        assert order_lead_time_days(["Sensors", "Controllers"], orders) == 20

    def test_lead_time_falls_back_to_overall_average_for_unknown_category(self):
        """Test the fallback for a category absent from order history."""
        orders = [
            {
                "category": "Sensors",
                "order_date": "2025-01-01T00:00:00",
                "expected_delivery": "2025-01-11T00:00:00",
            },
        ]
        assert order_lead_time_days(["Unknown"], orders) == 10

    def test_lead_time_ignores_unparseable_dates(self):
        """Test that bad dates do not crash the lead time calculation."""
        orders = [
            {
                "category": "Sensors",
                "order_date": "not-a-date",
                "expected_delivery": "2025-01-11T00:00:00",
            },
            {
                "category": "Sensors",
                "order_date": "2025-01-01T00:00:00",
                "expected_delivery": "2025-01-09T00:00:00",
            },
        ]
        assert order_lead_time_days(["Sensors"], orders) == 8


class TestInputBounds:
    """Non-finite or absurd numbers must be rejected with 422, never a 500."""

    @pytest.mark.parametrize("budget", ["inf", "nan", "1e308", "-1"])
    def test_recommendations_reject_bad_budget(self, client, budget):
        response = client.get(f"/api/restocking/recommendations?budget={budget}")
        assert response.status_code == 422

    def test_order_rejects_huge_quantity(self, client):
        payload = {"items": [{"sku": "WDG-001", "quantity": 10**30}], "budget": 100}
        assert client.post("/api/restocking/orders", json=payload).status_code == 422

    def test_order_rejects_infinite_budget(self, client):
        # Raw body: json= would refuse to serialize Infinity
        response = client.post(
            "/api/restocking/orders",
            content='{"items":[{"sku":"WDG-001","quantity":1}],"budget":1e999}',
            headers={"Content-Type": "application/json"},
        )
        assert response.status_code == 422

    def test_purchase_order_rejects_blank_supplier_and_infinite_cost(self, client):
        base = {
            "backlog_item_id": "1",
            "quantity": 1,
            "expected_delivery_date": "2026-12-30",
        }
        blank = client.post(
            "/api/purchase-orders",
            json={**base, "supplier_name": "   ", "unit_cost": 1},
        )
        assert blank.status_code == 422
        inf = client.post(
            "/api/purchase-orders",
            content='{"backlog_item_id":"1","supplier_name":"A","quantity":1,'
            '"unit_cost":1e999,"expected_delivery_date":"2026-12-30"}',
            headers={"Content-Type": "application/json"},
        )
        assert inf.status_code == 422

"""
Tests for the tasks and purchase-orders API endpoints.
"""

import re
from datetime import date

import pytest

from mock_data import purchase_orders, tasks

VALID_TASK = {"title": "Check stock", "priority": "high", "dueDate": "2025-10-01"}


@pytest.fixture(autouse=True)
def restore_shared_state():
    """Snapshot the in-memory lists before each test and restore them after."""
    tasks_snapshot = list(tasks)
    purchase_orders_snapshot = list(purchase_orders)
    yield
    tasks[:] = tasks_snapshot
    purchase_orders[:] = purchase_orders_snapshot


@pytest.fixture
def backlog_ids(client):
    """Ids of the backlog items, in API order."""
    return [item["id"] for item in client.get("/api/backlog").json()]


def purchase_order_payload(backlog_item_id, **overrides):
    payload = {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Supply",
        "quantity": 100,
        "unit_cost": 12.5,
        "expected_delivery_date": "2025-11-15",
        "notes": "Rush order",
    }
    return {**payload, **overrides}


class TestTasksEndpoints:
    """Test suite for the /api/tasks endpoints."""

    def test_get_tasks_empty_at_startup(self, client):
        """Test that the task list is empty when nothing was created."""
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        """Test creating a task returns 201 with a pending task."""
        response = client.post("/api/tasks", json=VALID_TASK)
        assert response.status_code == 201

        task = response.json()
        assert re.fullmatch(r"task-\d+", task["id"])
        assert task["title"] == "Check stock"
        assert task["priority"] == "high"
        assert task["dueDate"] == "2025-10-01"
        assert task["status"] == "pending"

        assert client.get("/api/tasks").json() == [task]

    def test_create_task_trims_title(self, client):
        """Test that surrounding whitespace is removed from the title."""
        response = client.post(
            "/api/tasks", json={**VALID_TASK, "title": "  Reorder  "}
        )
        assert response.status_code == 201
        assert response.json()["title"] == "Reorder"

    def test_create_task_ids_unique_after_delete(self, client):
        """Test that ids stay unique, even after a deletion."""
        first = client.post("/api/tasks", json=VALID_TASK).json()
        second = client.post("/api/tasks", json=VALID_TASK).json()
        client.delete(f"/api/tasks/{second['id']}")
        third = client.post("/api/tasks", json=VALID_TASK).json()

        assert len({first["id"], second["id"], third["id"]}) == 3

    def test_toggle_task_twice_returns_to_pending(self, client):
        """Test that PATCH toggles pending -> completed -> pending."""
        task_id = client.post("/api/tasks", json=VALID_TASK).json()["id"]

        first = client.patch(f"/api/tasks/{task_id}")
        assert first.status_code == 200
        assert first.json()["status"] == "completed"
        assert first.json()["id"] == task_id

        second = client.patch(f"/api/tasks/{task_id}")
        assert second.status_code == 200
        assert second.json()["status"] == "pending"

    def test_delete_task_then_not_found(self, client):
        """Test deleting a task, then deleting it again."""
        task_id = client.post("/api/tasks", json=VALID_TASK).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json() == {"id": task_id, "deleted": True}
        assert client.get("/api/tasks").json() == []

        assert client.delete(f"/api/tasks/{task_id}").status_code == 404

    def test_toggle_nonexistent_task(self, client):
        """Test that PATCH on an unknown id returns 404."""
        response = client.patch("/api/tasks/task-999999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_delete_nonexistent_task(self, client):
        """Test that DELETE on an unknown id returns 404."""
        response = client.delete("/api/tasks/task-999999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    @pytest.mark.parametrize(
        "overrides",
        [
            {"priority": "urgent"},
            {"dueDate": "2025-13-45"},
            {"dueDate": "not-a-date"},
            {"title": ""},
            {"title": "   "},
        ],
    )
    def test_create_task_invalid_input(self, client, overrides):
        """Test that invalid priority, date or title is rejected with 422."""
        response = client.post("/api/tasks", json={**VALID_TASK, **overrides})
        assert response.status_code == 422
        assert client.get("/api/tasks").json() == []

    def test_create_task_missing_fields(self, client):
        """Test that a body without required fields is rejected with 422."""
        assert client.post("/api/tasks", json={}).status_code == 422


class TestPurchaseOrdersEndpoints:
    """Test suite for the /api/purchase-orders endpoints."""

    def test_create_purchase_order(self, client, backlog_ids):
        """Test creating a purchase order returns 201 with all fields."""
        response = client.post(
            "/api/purchase-orders", json=purchase_order_payload(backlog_ids[0])
        )
        assert response.status_code == 201

        po = response.json()
        assert re.fullmatch(r"PO-\d{4}", po["id"])
        assert po["backlog_item_id"] == backlog_ids[0]
        assert po["supplier_name"] == "Acme Supply"
        assert po["quantity"] == 100
        assert po["unit_cost"] == 12.5
        assert po["expected_delivery_date"] == "2025-11-15"
        assert po["status"] == "Pending"
        assert po["created_date"] == date.today().isoformat()
        assert po["notes"] == "Rush order"

    def test_create_purchase_order_ids_unique(self, client, backlog_ids):
        """Test that two purchase orders get distinct sequential ids."""
        first = client.post(
            "/api/purchase-orders", json=purchase_order_payload(backlog_ids[0])
        ).json()
        second = client.post(
            "/api/purchase-orders", json=purchase_order_payload(backlog_ids[1])
        ).json()

        assert first["id"] != second["id"]
        assert int(second["id"][3:]) == int(first["id"][3:]) + 1

    def test_get_purchase_order_by_backlog_item_id(self, client, backlog_ids):
        """Test that the created order is returned by its backlog item id."""
        created = client.post(
            "/api/purchase-orders", json=purchase_order_payload(backlog_ids[0])
        ).json()

        response = client.get(f"/api/purchase-orders/{backlog_ids[0]}")
        assert response.status_code == 200
        assert response.json() == created

    def test_get_purchase_order_by_po_id_not_found(self, client, backlog_ids):
        """Test that the lookup key is the backlog item id, not the PO id."""
        created = client.post(
            "/api/purchase-orders", json=purchase_order_payload(backlog_ids[0])
        ).json()
        assert client.get(f"/api/purchase-orders/{created['id']}").status_code == 404

    def test_get_purchase_order_without_po(self, client, backlog_ids):
        """Test that GET returns 404 for a backlog item with no purchase order."""
        response = client.get(f"/api/purchase-orders/{backlog_ids[0]}")
        assert response.status_code == 404
        assert "detail" in response.json()

    def test_create_purchase_order_unknown_backlog_item(self, client):
        """Test that an unknown backlog item returns 404."""
        response = client.post(
            "/api/purchase-orders", json=purchase_order_payload("nonexistent-999")
        )
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    @pytest.mark.parametrize(
        "overrides",
        [
            {"quantity": 0},
            {"quantity": -5},
            {"unit_cost": -0.01},
            {"expected_delivery_date": "2025-02-30"},
            {"expected_delivery_date": "soon"},
        ],
    )
    def test_create_purchase_order_invalid_input(self, client, backlog_ids, overrides):
        """Test that invalid quantity, cost or date is rejected with 422."""
        response = client.post(
            "/api/purchase-orders",
            json=purchase_order_payload(backlog_ids[0], **overrides),
        )
        assert response.status_code == 422
        assert client.get(f"/api/purchase-orders/{backlog_ids[0]}").status_code == 404

    def test_create_purchase_order_zero_unit_cost_allowed(self, client, backlog_ids):
        """Test that a zero unit cost is accepted (only negatives are rejected)."""
        response = client.post(
            "/api/purchase-orders",
            json=purchase_order_payload(backlog_ids[0], unit_cost=0),
        )
        assert response.status_code == 201

    def test_create_purchase_order_without_notes(self, client, backlog_ids):
        """Test that notes are optional."""
        payload = purchase_order_payload(backlog_ids[0])
        del payload["notes"]
        response = client.post("/api/purchase-orders", json=payload)
        assert response.status_code == 201
        assert response.json()["notes"] is None

    def test_create_purchase_order_duplicate(self, client, backlog_ids):
        """Test that a second order for the same backlog item returns 409."""
        payload = purchase_order_payload(backlog_ids[0])
        assert client.post("/api/purchase-orders", json=payload).status_code == 201

        response = client.post("/api/purchase-orders", json=payload)
        assert response.status_code == 409
        assert "already" in response.json()["detail"].lower()

    def test_backlog_has_purchase_order_flips_for_that_item_only(
        self, client, backlog_ids
    ):
        """Test that /api/backlog flags only the item that received a purchase order."""
        before = client.get("/api/backlog").json()
        assert all(item["has_purchase_order"] is False for item in before)

        client.post("/api/purchase-orders", json=purchase_order_payload(backlog_ids[0]))

        after = client.get("/api/backlog").json()
        flags = {item["id"]: item["has_purchase_order"] for item in after}
        assert flags[backlog_ids[0]] is True
        assert all(
            flag is False
            for item_id, flag in flags.items()
            if item_id != backlog_ids[0]
        )


class TestExistingReportEndpoints:
    """Coverage for existing read-only endpoints that had no tests."""

    def test_quarterly_reports_structure(self, client):
        """Test that quarterly reports are sorted and internally consistent."""
        response = client.get("/api/reports/quarterly")
        assert response.status_code == 200

        data = response.json()
        assert len(data) > 0
        assert [row["quarter"] for row in data] == sorted(
            row["quarter"] for row in data
        )
        for row in data:
            assert row["delivered_orders"] <= row["total_orders"]
            assert 0 <= row["fulfillment_rate"] <= 100

    def test_monthly_trends_match_orders(self, client):
        """Test that monthly trends add up to the total number of orders."""
        response = client.get("/api/reports/monthly-trends")
        assert response.status_code == 200

        data = response.json()
        assert [row["month"] for row in data] == sorted(row["month"] for row in data)
        assert sum(row["order_count"] for row in data) == len(
            client.get("/api/orders").json()
        )

    def test_orders_month_and_quarter_filters(self, client):
        """Test the month and quarter filters of /api/orders."""
        month_orders = client.get("/api/orders?month=2025-01").json()
        assert all("2025-01" in order["order_date"] for order in month_orders)

        quarter_orders = client.get("/api/orders?month=Q1-2025").json()
        assert len(quarter_orders) >= len(month_orders)

    def test_get_order_by_id_and_missing(self, client):
        """Test fetching an order by id and the 404 for an unknown id."""
        order_id = client.get("/api/orders").json()[0]["id"]
        assert client.get(f"/api/orders/{order_id}").json()["id"] == order_id
        assert client.get("/api/orders/nonexistent-999").status_code == 404

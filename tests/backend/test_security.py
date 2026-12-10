"""
Security hardening tests: CORS, Host header, size caps and month filtering.
"""

import pytest

DEV_ORIGIN = "http://localhost:3000"
EVIL_ORIGIN = "http://evil.example"


class TestCors:
    def _preflight(self, client, origin):
        return client.options(
            "/api/tasks",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "DELETE",
            },
        )

    def test_dev_frontend_origin_is_allowed(self, client):
        response = self._preflight(client, DEV_ORIGIN)
        assert response.headers.get("access-control-allow-origin") == DEV_ORIGIN

    def test_foreign_origin_is_not_reflected(self, client):
        response = self._preflight(client, EVIL_ORIGIN)
        assert "access-control-allow-origin" not in response.headers

    def test_credentials_are_not_allowed(self, client):
        response = self._preflight(client, DEV_ORIGIN)
        assert "access-control-allow-credentials" not in response.headers


class TestHostAndHeaders:
    def test_unexpected_host_header_is_rejected(self, client):
        response = client.get("/api/inventory", headers={"Host": "evil.example"})
        assert response.status_code == 400

    def test_security_headers_are_present(self, client):
        response = client.get("/api/inventory")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"


class TestSizeCaps:
    def test_task_title_too_long_is_rejected(self, client):
        payload = {"title": "x" * 201, "priority": "low", "dueDate": "2026-12-31"}
        assert client.post("/api/tasks", json=payload).status_code == 422

    def test_purchase_order_notes_too_long_is_rejected(self, client):
        payload = {
            "backlog_item_id": "1",
            "supplier_name": "Acme",
            "quantity": 1,
            "unit_cost": 1,
            "expected_delivery_date": "2026-12-30",
            "notes": "n" * 2001,
        }
        assert client.post("/api/purchase-orders", json=payload).status_code == 422


class TestMonthFilter:
    @pytest.mark.parametrize("fragment", ["01", "-0", "2025", "T00"])
    def test_partial_month_values_do_not_match_everything(self, client, fragment):
        """A fragment of a date must not match: only a full YYYY-MM does."""
        assert client.get(f"/api/orders?month={fragment}").json() == []

    def test_full_month_matches_only_that_month(self, client):
        orders = client.get("/api/orders?month=2025-03").json()
        assert orders
        assert all(o["order_date"].startswith("2025-03") for o in orders)

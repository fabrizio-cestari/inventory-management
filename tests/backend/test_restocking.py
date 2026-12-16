"""
Tests for restocking recommendation and restock order API endpoints.
"""
from datetime import datetime, timedelta

import pytest

import mock_data


@pytest.fixture(autouse=True)
def clear_restock_orders():
    """Restock orders live in a module-level list; reset it around each test."""
    mock_data.restock_orders.clear()
    yield
    mock_data.restock_orders.clear()


class TestDemandCostFields:
    """Demand forecasts carry the cost and lead-time data restocking needs."""

    def test_demand_forecasts_have_cost_and_lead_time(self, client):
        """Test that every demand forecast has unit_cost and lead_time_days."""
        response = client.get("/api/demand")
        assert response.status_code == 200

        for forecast in response.json():
            assert isinstance(forecast["unit_cost"], (int, float))
            assert forecast["unit_cost"] > 0
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["lead_time_days"] > 0


class TestRestockRecommendationEndpoints:
    """Test suite for GET /api/restock/recommendations."""

    def test_get_recommendations_zero_budget(self, client):
        """Test that a zero budget recommends nothing."""
        response = client.get("/api/restock/recommendations?budget=0")
        assert response.status_code == 200

        data = response.json()
        assert data["items"] == []
        assert data["total_cost"] == 0
        assert data["remaining_budget"] == 0
        assert data["max_budget"] > 0

    def test_get_recommendations_full_budget_covers_all_gaps(self, client):
        """Test that a budget above max_budget covers every positive demand gap."""
        demand = client.get("/api/demand").json()
        gaps = {
            f["item_sku"]: f["forecasted_demand"] - f["current_demand"]
            for f in demand
            if f["forecasted_demand"] > f["current_demand"]
        }

        response = client.get("/api/restock/recommendations?budget=1000000")
        data = response.json()

        assert {i["sku"]: i["quantity"] for i in data["items"]} == gaps
        assert abs(data["total_cost"] - data["max_budget"]) < 0.01

    def test_recommendations_skip_items_without_gap(self, client):
        """Test that items with falling demand are never recommended."""
        data = client.get("/api/restock/recommendations?budget=1000000").json()
        skus = [i["sku"] for i in data["items"]]
        assert "MTR-304" not in skus  # forecast 35 < current 50

    def test_recommendations_stay_within_budget(self, client):
        """Test that totals never exceed the budget across a range of budgets."""
        for budget in [10, 100, 500, 1234.56, 2000, 3500]:
            data = client.get(f"/api/restock/recommendations?budget={budget}").json()
            assert data["total_cost"] <= budget + 0.01
            assert abs(data["remaining_budget"] - (budget - data["total_cost"])) < 0.01
            for item in data["items"]:
                assert abs(item["line_total"] - item["quantity"] * item["unit_cost"]) < 0.01
                assert 0 < item["quantity"] <= item["demand_gap"]

    def test_recommendations_prioritize_increasing_trend(self, client):
        """Test ranking: increasing trend first, then largest gap, with a partial last item."""
        data = client.get("/api/restock/recommendations?budget=2000").json()
        items = data["items"]

        # WDG-001 (gap 150 @ 12.50 = 1875) fits fully; FLT-405 gets the 125 left over.
        assert items[0]["sku"] == "WDG-001"
        assert items[0]["quantity"] == 150
        assert items[1]["sku"] == "FLT-405"
        assert items[1]["quantity"] == 13  # floor(125 / 8.95)
        assert all(i["trend"] == "increasing" for i in items)

    def test_get_recommendations_negative_budget(self, client):
        """Test that a negative budget is rejected."""
        response = client.get("/api/restock/recommendations?budget=-5")
        assert response.status_code == 422

    @pytest.mark.parametrize("budget", ["nan", "inf"])
    def test_get_recommendations_non_finite_budget(self, client, budget):
        """Test that NaN/infinite budgets are rejected instead of crashing."""
        response = client.get(f"/api/restock/recommendations?budget={budget}")
        assert response.status_code == 422


class TestRestockOrderEndpoints:
    """Test suite for /api/restock-orders."""

    def test_get_restock_orders_empty(self, client):
        """Test that no restock orders exist initially."""
        response = client.get("/api/restock-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_restock_order(self, client):
        """Test submitting a restock order and its derived lead time and delivery."""
        recommendation = client.get("/api/restock/recommendations?budget=2500").json()

        response = client.post("/api/restock-orders", json={"budget": 2500})
        assert response.status_code == 201

        order = response.json()
        assert order["status"] == "Submitted"
        assert order["order_number"].startswith("RST-")
        assert order["budget"] == 2500
        assert order["items"] == recommendation["items"]
        assert abs(order["total_cost"] - recommendation["total_cost"]) < 0.01

        # Lead time is that of the slowest item in the order.
        assert order["lead_time_days"] == max(i["lead_time_days"] for i in order["items"])
        order_date = datetime.fromisoformat(order["order_date"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert expected - order_date == timedelta(days=order["lead_time_days"])

    def test_created_orders_listed_newest_first(self, client):
        """Test that submitted orders appear in GET, newest first."""
        first = client.post("/api/restock-orders", json={"budget": 500}).json()
        second = client.post("/api/restock-orders", json={"budget": 1000}).json()

        data = client.get("/api/restock-orders").json()
        assert [o["id"] for o in data] == [second["id"], first["id"]]
        assert first["order_number"] != second["order_number"]

    def test_create_restock_order_zero_budget(self, client):
        """Test that a budget too low for any item is rejected."""
        response = client.post("/api/restock-orders", json={"budget": 0})
        assert response.status_code == 400
        assert "detail" in response.json()
        assert client.get("/api/restock-orders").json() == []

    def test_create_restock_order_negative_budget(self, client):
        """Test that a negative budget fails validation."""
        response = client.post("/api/restock-orders", json={"budget": -100})
        assert response.status_code == 422

    def test_create_restock_order_missing_budget(self, client):
        """Test that a missing budget fails validation."""
        response = client.post("/api/restock-orders", json={})
        assert response.status_code == 422

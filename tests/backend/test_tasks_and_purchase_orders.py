"""
Tests for the tasks and purchase order API endpoints.
"""
import pytest

import mock_data


@pytest.fixture(autouse=True)
def reset_in_memory_state():
    """Tasks and POs live in server memory; isolate each test."""
    saved_pos = list(mock_data.purchase_orders)
    mock_data.tasks.clear()
    yield
    mock_data.tasks.clear()
    mock_data.purchase_orders[:] = saved_pos


def first_backlog_item(client):
    items = client.get("/api/backlog").json()
    assert len(items) > 0
    return items[0]


def valid_po(backlog_item_id, **overrides):
    body = {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Acme Supply",
        "quantity": 50,
        "unit_cost": 12.5,
        "expected_delivery_date": "2026-01-15",
        "notes": "Rush",
    }
    body.update(overrides)
    return body


class TestTaskEndpoints:
    """Test suite for /api/tasks."""

    def test_get_tasks_empty(self, client):
        """No tasks exist until one is created."""
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        """Creating a task returns it as pending with a string id."""
        response = client.post(
            "/api/tasks",
            json={"title": "  Count bins  ", "priority": "high", "dueDate": "2026-01-10"},
        )
        assert response.status_code == 201

        task = response.json()
        assert isinstance(task["id"], str)
        assert task["title"] == "Count bins"
        assert task["priority"] == "high"
        assert task["dueDate"] == "2026-01-10"
        assert task["status"] == "pending"

    def test_get_tasks_newest_first(self, client):
        """Listed tasks come back newest first."""
        client.post("/api/tasks", json={"title": "First", "dueDate": "2026-01-10"})
        client.post("/api/tasks", json={"title": "Second", "dueDate": "2026-01-11"})

        titles = [t["title"] for t in client.get("/api/tasks").json()]
        assert titles == ["Second", "First"]

    def test_task_ids_unique(self, client):
        """Each created task gets a distinct id."""
        ids = {
            client.post("/api/tasks", json={"title": f"T{i}", "dueDate": "2026-01-10"}).json()["id"]
            for i in range(3)
        }
        assert len(ids) == 3

    def test_toggle_task(self, client):
        """PATCH flips the status and flips it back."""
        task_id = client.post("/api/tasks", json={"title": "T", "dueDate": "2026-01-10"}).json()["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        assert client.patch(f"/api/tasks/{task_id}").json()["status"] == "pending"

    def test_delete_task(self, client):
        """DELETE removes the task from the list."""
        task_id = client.post("/api/tasks", json={"title": "T", "dueDate": "2026-01-10"}).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["id"] == task_id
        assert client.get("/api/tasks").json() == []

    @pytest.mark.parametrize("method", ["patch", "delete"])
    def test_nonexistent_task(self, client, method):
        """Unknown task ids return 404."""
        response = getattr(client, method)("/api/tasks/task-999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    @pytest.mark.parametrize(
        "body",
        [
            {"title": "", "dueDate": "2026-01-10"},
            {"title": "T", "priority": "urgent", "dueDate": "2026-01-10"},
            {"title": "T"},
        ],
    )
    def test_create_task_validation(self, client, body):
        """Empty title, unknown priority or missing date are rejected."""
        assert client.post("/api/tasks", json=body).status_code == 422

    def test_create_task_invalid_date(self, client):
        """A due date that isn't YYYY-MM-DD is a 400."""
        response = client.post("/api/tasks", json={"title": "T", "dueDate": "next week"})
        assert response.status_code == 400


class TestPurchaseOrderEndpoints:
    """Test suite for /api/purchase-orders."""

    def test_create_purchase_order(self, client):
        """Creating a PO returns it with server-set id, status and date."""
        item = first_backlog_item(client)
        response = client.post("/api/purchase-orders", json=valid_po(item["id"]))
        assert response.status_code == 201

        po = response.json()
        assert po["id"].startswith("PO-")
        assert po["backlog_item_id"] == item["id"]
        assert po["supplier_name"] == "Acme Supply"
        assert po["quantity"] == 50
        assert abs(po["unit_cost"] - 12.5) < 0.01
        assert po["expected_delivery_date"] == "2026-01-15"
        assert po["status"] == "Pending"
        assert len(po["created_date"]) == 10

    def test_get_purchase_order_by_backlog_item(self, client):
        """A created PO can be fetched by its backlog item id."""
        item = first_backlog_item(client)
        created = client.post("/api/purchase-orders", json=valid_po(item["id"])).json()

        response = client.get(f"/api/purchase-orders/{item['id']}")
        assert response.status_code == 200
        assert response.json() == created

    def test_backlog_reflects_purchase_order(self, client):
        """The backlog marks items that have a PO and carries its id."""
        item = first_backlog_item(client)
        assert item["has_purchase_order"] is False
        assert item["purchase_order_id"] is None

        po = client.post("/api/purchase-orders", json=valid_po(item["id"])).json()

        updated = next(b for b in client.get("/api/backlog").json() if b["id"] == item["id"])
        assert updated["has_purchase_order"] is True
        assert updated["purchase_order_id"] == po["id"]

    def test_get_nonexistent_purchase_order(self, client):
        """A backlog item without a PO returns 404."""
        item = first_backlog_item(client)
        response = client.get(f"/api/purchase-orders/{item['id']}")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_create_purchase_order_unknown_backlog_item(self, client):
        """A PO for an unknown backlog item is a 404."""
        response = client.post("/api/purchase-orders", json=valid_po("nonexistent-999"))
        assert response.status_code == 404

    def test_create_duplicate_purchase_order(self, client):
        """Only one PO per backlog item."""
        item = first_backlog_item(client)
        assert client.post("/api/purchase-orders", json=valid_po(item["id"])).status_code == 201
        assert client.post("/api/purchase-orders", json=valid_po(item["id"])).status_code == 409

    @pytest.mark.parametrize(
        "overrides",
        [
            {"supplier_name": ""},
            {"quantity": 0},
            {"unit_cost": -1},
        ],
    )
    def test_create_purchase_order_validation(self, client, overrides):
        """Empty supplier, non-positive quantity or cost are rejected."""
        item = first_backlog_item(client)
        response = client.post("/api/purchase-orders", json=valid_po(item["id"], **overrides))
        assert response.status_code == 422

    def test_create_purchase_order_invalid_date(self, client):
        """A delivery date that isn't YYYY-MM-DD is a 400."""
        item = first_backlog_item(client)
        response = client.post(
            "/api/purchase-orders", json=valid_po(item["id"], expected_delivery_date="15/01/2026")
        )
        assert response.status_code == 400

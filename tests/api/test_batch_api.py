"""
API integration tests for BatchViewSet and StageViewSet.

These tests hit the full Django/DRF stack (URLs → views → serializers → service → DB).
They complement the service unit tests — here we verify:
  - Auth/permission gates work
  - Request/response shapes are correct
  - HTTP status codes match expectations
  - Service errors surface as 409 Conflict

We don't re-test all service-level transition logic here — that's covered in
tests/services/test_batch_service.py.
"""

import pytest
from rest_framework import status
from rest_framework.test import APIClient

from apps.core.models import Batch, BatchTransition
from tests.factories import AdminUserFactory, BatchFactory, StageFactory, UserFactory


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def api_client():
    return APIClient()


@pytest.fixture
def admin_client(db):
    user = AdminUserFactory()
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.fixture
def operator_client(db):
    user = UserFactory(role="operator")
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.fixture
def viewer_client(db):
    user = UserFactory(role="viewer")
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


# ---------------------------------------------------------------------------
# Auth guard
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestAuthRequired:
    def test_batch_list_requires_auth(self, api_client):
        resp = api_client.get("/api/v1/batches/")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_stage_list_requires_auth(self, api_client):
        resp = api_client.get("/api/v1/stages/")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED


# ---------------------------------------------------------------------------
# StageViewSet
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestStageViewSet:
    def test_list_returns_all_stages(self, admin_client):
        client, _ = admin_client
        StageFactory(code="BOYASH", name="Boyash")
        StageFactory(code="YUVISH", name="Yuvish")

        resp = client.get("/api/v1/stages/")
        assert resp.status_code == status.HTTP_200_OK
        # DefaultRouter wraps list in {count, results}
        assert resp.data["count"] == 2

    def test_active_filter(self, admin_client):
        client, _ = admin_client
        StageFactory(code="BOYASH", is_active=True)
        StageFactory(code="ARXIV", is_active=False)

        resp = client.get("/api/v1/stages/?active=true")
        assert resp.data["count"] == 1
        assert resp.data["results"][0]["code"] == "BOYASH"

    def test_viewer_can_list(self, viewer_client):
        client, _ = viewer_client
        StageFactory()
        resp = client.get("/api/v1/stages/")
        assert resp.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# Batch create
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestBatchCreate:
    def test_admin_can_create(self, admin_client):
        client, user = admin_client
        payload = {
            "code": "TEST-001",
            "customer": "ASHAN",
            "color_code": "BC-0007",
            "fabric_type": "30/1 KCM SUPREM",
            "weight_kg": "17.00",
        }
        resp = client.post("/api/v1/batches/", payload)
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["code"] == "TEST-001"
        assert resp.data["status"] == Batch.Status.PENDING
        assert resp.data["created_by_username"] == user.username

    def test_operator_cannot_create(self, operator_client):
        client, _ = operator_client
        resp = client.post("/api/v1/batches/", {"code": "X"})
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_viewer_cannot_create(self, viewer_client):
        client, _ = viewer_client
        resp = client.post("/api/v1/batches/", {"code": "X"})
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_duplicate_code_returns_400(self, admin_client):
        client, user = admin_client
        BatchFactory(code="DUP-001", created_by=user)
        payload = {
            "code": "DUP-001",
            "customer": "X",
            "color_code": "Y",
            "fabric_type": "Z",
            "weight_kg": "10.00",
        }
        resp = client.post("/api/v1/batches/", payload)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


# ---------------------------------------------------------------------------
# Batch list & detail
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestBatchReadEndpoints:
    def test_list_returns_batches(self, admin_client):
        client, user = admin_client
        BatchFactory.create_batch(3, created_by=user)
        resp = client.get("/api/v1/batches/")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 3

    def test_filter_by_status(self, admin_client):
        client, user = admin_client
        BatchFactory(status="pending", created_by=user)
        BatchFactory(status="completed", created_by=user)
        resp = client.get("/api/v1/batches/?status=pending")
        assert resp.data["count"] == 1

    def test_filter_by_stage(self, admin_client):
        client, user = admin_client
        stage = StageFactory(code="BOYASH")
        BatchFactory(current_stage=stage, status="in_stage", created_by=user)
        BatchFactory(current_stage=None, created_by=user)
        resp = client.get("/api/v1/batches/?stage=BOYASH")
        assert resp.data["count"] == 1

    def test_detail_returns_nested_stage(self, admin_client):
        client, user = admin_client
        stage = StageFactory(code="RAM", name="RAM stenter")
        batch = BatchFactory(current_stage=stage, created_by=user)
        resp = client.get(f"/api/v1/batches/{batch.id}/")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["current_stage"]["code"] == "RAM"

    def test_viewer_can_read(self, viewer_client):
        client, _ = viewer_client
        # need a user for created_by, create separately
        admin = AdminUserFactory()
        batch = BatchFactory(created_by=admin)
        resp = client.get(f"/api/v1/batches/{batch.id}/")
        assert resp.status_code == status.HTTP_200_OK


# ---------------------------------------------------------------------------
# Transition actions — happy paths
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestTransitionActions:
    def test_send(self, operator_client):
        client, user = operator_client
        admin = AdminUserFactory()
        batch = BatchFactory(status="pending", created_by=admin)
        stage = StageFactory(code="BOYASH", is_active=True)

        resp = client.post(
            f"/api/v1/batches/{batch.id}/send/",
            {"to_stage": stage.id, "notes": "Shoshilinch"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["action"] == BatchTransition.Action.SEND
        assert resp.data["to_stage"] == stage.id

        batch.refresh_from_db()
        assert batch.status == Batch.Status.IN_TRANSIT

    def test_accept(self, operator_client):
        client, user = operator_client
        admin = AdminUserFactory()
        stage = StageFactory(code="BOYASH", is_active=True)
        batch = BatchFactory(status="in_transit", current_stage=stage, created_by=admin)

        resp = client.post(f"/api/v1/batches/{batch.id}/accept/")
        assert resp.status_code == status.HTTP_200_OK
        batch.refresh_from_db()
        assert batch.status == Batch.Status.IN_STAGE

    def test_complete_stage_with_measurements(self, operator_client):
        client, user = operator_client
        admin = AdminUserFactory()
        stage = StageFactory(code="BOYASH", is_active=True)
        batch = BatchFactory(status="in_stage", current_stage=stage, created_by=admin)

        payload = {
            "measurements": {"output_weight_kg": 143.5, "width_cm": 90},
            "notes": "Normal chiqdi",
        }
        resp = client.post(f"/api/v1/batches/{batch.id}/complete-stage/", payload, format="json")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["measurements"] == {"output_weight_kg": 143.5, "width_cm": 90}

        batch.refresh_from_db()
        assert batch.status == Batch.Status.PENDING

    def test_return_batch(self, operator_client):
        client, user = operator_client
        admin = AdminUserFactory()
        stage_a = StageFactory(code="YUVISH", is_active=True)
        stage_b = StageFactory(code="BOYASH", is_active=True)
        batch = BatchFactory(status="in_stage", current_stage=stage_a, created_by=admin)

        resp = client.post(
            f"/api/v1/batches/{batch.id}/return/",
            {"to_stage": stage_b.id, "reason": "Rang noto'g'ri"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["action"] == BatchTransition.Action.RETURN
        batch.refresh_from_db()
        assert batch.current_stage == stage_b

    def test_finish(self, admin_client):
        client, user = admin_client
        stage = StageFactory(code="UPAKOVKA", is_active=True)
        batch = BatchFactory(status="in_stage", current_stage=stage, created_by=user)

        resp = client.post(
            f"/api/v1/batches/{batch.id}/finish/",
            {"measurements": {"final_weight_kg": 140}},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        batch.refresh_from_db()
        assert batch.status == Batch.Status.COMPLETED

    def test_reject(self, operator_client):
        client, user = operator_client
        admin = AdminUserFactory()
        stage = StageFactory(code="BOYASH", is_active=True)
        batch = BatchFactory(status="in_stage", current_stage=stage, created_by=admin)

        resp = client.post(
            f"/api/v1/batches/{batch.id}/reject/",
            {"reason": "Teshik"},
        )
        assert resp.status_code == status.HTTP_200_OK
        batch.refresh_from_db()
        assert batch.status == Batch.Status.REJECTED


# ---------------------------------------------------------------------------
# Permission gates on actions
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestActionPermissions:
    def test_viewer_cannot_send(self, viewer_client):
        client, _ = viewer_client
        admin = AdminUserFactory()
        stage = StageFactory(is_active=True)
        batch = BatchFactory(created_by=admin)
        resp = client.post(
            f"/api/v1/batches/{batch.id}/send/",
            {"to_stage": stage.id},
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN

    def test_viewer_cannot_reject(self, viewer_client):
        client, _ = viewer_client
        admin = AdminUserFactory()
        batch = BatchFactory(created_by=admin)
        resp = client.post(f"/api/v1/batches/{batch.id}/reject/", {})
        assert resp.status_code == status.HTTP_403_FORBIDDEN


# ---------------------------------------------------------------------------
# 409 Conflict on invalid transitions
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestTransitionConflicts:
    def test_send_in_transit_returns_409(self, operator_client):
        client, _ = operator_client
        admin = AdminUserFactory()
        stage = StageFactory(code="BOYASH", is_active=True)
        batch = BatchFactory(status="in_transit", current_stage=stage, created_by=admin)

        resp = client.post(
            f"/api/v1/batches/{batch.id}/send/",
            {"to_stage": stage.id},
        )
        assert resp.status_code == status.HTTP_409_CONFLICT
        assert "detail" in resp.data

    def test_accept_pending_returns_409(self, operator_client):
        client, _ = operator_client
        admin = AdminUserFactory()
        batch = BatchFactory(status="pending", created_by=admin)

        resp = client.post(f"/api/v1/batches/{batch.id}/accept/")
        assert resp.status_code == status.HTTP_409_CONFLICT

    def test_reject_completed_returns_409(self, admin_client):
        client, user = admin_client
        batch = BatchFactory(status="completed", created_by=user)

        resp = client.post(f"/api/v1/batches/{batch.id}/reject/", {})
        assert resp.status_code == status.HTTP_409_CONFLICT


# ---------------------------------------------------------------------------
# History endpoint
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestHistoryEndpoint:
    def test_returns_transitions_in_order(self, operator_client):
        client, user = operator_client
        admin = AdminUserFactory()
        stage_a = StageFactory(code="BOYASH", is_active=True)
        stage_b = StageFactory(code="YUVISH", is_active=True)
        batch = BatchFactory(created_by=admin)

        # Drive through a lifecycle via service directly (already tested separately)
        from apps.services.batch_service import BatchService

        BatchService.send_to_stage(batch, stage_a, admin)
        BatchService.accept_at_stage(batch, admin)
        BatchService.complete_at_stage(batch, admin)
        BatchService.send_to_stage(batch, stage_b, admin)

        resp = client.get(f"/api/v1/batches/{batch.id}/history/")
        assert resp.status_code == status.HTTP_200_OK
        actions = [t["action"] for t in resp.data]
        assert actions == [
            BatchTransition.Action.SEND,
            BatchTransition.Action.ACCEPT,
            BatchTransition.Action.COMPLETE,
            BatchTransition.Action.SEND,
        ]

    def test_viewer_can_view_history(self, viewer_client):
        client, _ = viewer_client
        admin = AdminUserFactory()
        batch = BatchFactory(created_by=admin)
        resp = client.get(f"/api/v1/batches/{batch.id}/history/")
        assert resp.status_code == status.HTTP_200_OK

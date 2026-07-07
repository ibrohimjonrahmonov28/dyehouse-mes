"""
Dashboard endpoint + AnalyticsService tests.

Dwell-time tests manipulate BatchTransition.timestamp via QuerySet.update()
(bypasses auto_now_add) to get deterministic timing without mocking.
"""

from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.core.models import Batch, BatchTransition
from apps.services.analytics_service import AnalyticsService
from apps.services.batch_service import BatchService
from tests.factories import AdminUserFactory, BatchFactory, StageFactory, UserFactory


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _set_ts(transition: BatchTransition, dt) -> None:
    """Override auto_now_add timestamp for test control."""
    BatchTransition.objects.filter(pk=transition.pk).update(timestamp=dt)


@pytest.fixture
def client_admin(db):
    user = AdminUserFactory()
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


@pytest.fixture
def client_viewer(db):
    user = UserFactory(role="viewer")
    client = APIClient()
    client.force_authenticate(user=user)
    return client, user


# ---------------------------------------------------------------------------
# stage_summary
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestStageSummary:
    def test_includes_all_active_stages(self):
        StageFactory(code="BOYASH", is_active=True)
        StageFactory(code="YUVISH", is_active=True)
        StageFactory(code="ARXIV", is_active=False)  # should be excluded

        result = AnalyticsService.stage_summary()
        codes = [r["code"] for r in result]
        assert "BOYASH" in codes
        assert "YUVISH" in codes
        assert "ARXIV" not in codes

    def test_counts_in_transit_and_in_stage(self):
        admin = AdminUserFactory()
        stage = StageFactory(code="BOYASH")
        BatchFactory(status="in_transit", current_stage=stage, created_by=admin)
        BatchFactory(status="in_transit", current_stage=stage, created_by=admin)
        BatchFactory(status="in_stage", current_stage=stage, created_by=admin)

        result = AnalyticsService.stage_summary()
        boyash = next(r for r in result if r["code"] == "BOYASH")

        assert boyash["in_transit"] == 2
        assert boyash["in_stage"] == 1
        assert boyash["total"] == 3

    def test_empty_stage_still_appears(self):
        StageFactory(code="SANFOR")
        result = AnalyticsService.stage_summary()
        sanfor = next((r for r in result if r["code"] == "SANFOR"), None)
        assert sanfor is not None
        assert sanfor["total"] == 0

    def test_completed_batches_not_counted(self):
        admin = AdminUserFactory()
        stage = StageFactory(code="QC")
        BatchFactory(status="completed", current_stage=stage, created_by=admin)

        result = AnalyticsService.stage_summary()
        qc = next((r for r in result if r["code"] == "QC"), None)
        assert qc is None or qc["total"] == 0


# ---------------------------------------------------------------------------
# overall_summary
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestOverallSummary:
    def test_counts_each_status(self):
        admin = AdminUserFactory()
        BatchFactory(status="pending", created_by=admin)
        BatchFactory(status="pending", created_by=admin)
        BatchFactory(status="in_transit", created_by=admin)
        BatchFactory(status="in_stage", created_by=admin)
        BatchFactory(status="completed", created_by=admin)
        BatchFactory(status="rejected", created_by=admin)

        s = AnalyticsService.overall_summary()
        assert s["pending"] == 2
        assert s["in_transit"] == 1
        assert s["in_stage"] == 1
        assert s["completed_total"] == 1
        assert s["rejected_total"] == 1
        assert s["total_active"] == 4  # pending + in_transit + in_stage

    def test_completed_today(self):
        admin = AdminUserFactory()
        stage = StageFactory(code="UPAKOVKA", is_active=True)
        batch = BatchFactory(status="in_stage", current_stage=stage, created_by=admin)

        BatchService.mark_completed(batch, admin)

        s = AnalyticsService.overall_summary()
        assert s["completed_today"] >= 1

    def test_rejected_today(self):
        admin = AdminUserFactory()
        stage = StageFactory(is_active=True)
        batch = BatchFactory(status="in_stage", current_stage=stage, created_by=admin)

        BatchService.reject(batch, admin, reason="Teshik")

        s = AnalyticsService.overall_summary()
        assert s["rejected_today"] >= 1


# ---------------------------------------------------------------------------
# dwell_time_by_stage
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestDwellTime:
    def _make_visit(self, batch, stage, actor, sent_at, accepted_at, completed_at):
        """Drive batch through send→accept→complete with controlled timestamps."""
        # Drive via service (current_stage must be right for the calls)
        if batch.status == Batch.Status.IN_STAGE:
            # complete the previous stage first so we can send
            pass

        t_send = BatchService.send_to_stage(batch, stage, actor)
        _set_ts(t_send, sent_at)

        batch.refresh_from_db()
        t_accept = BatchService.accept_at_stage(batch, actor)
        _set_ts(t_accept, accepted_at)

        batch.refresh_from_db()
        t_complete = BatchService.complete_at_stage(batch, actor)
        _set_ts(t_complete, completed_at)

        batch.refresh_from_db()
        return t_send, t_accept, t_complete

    def test_wait_time_calculated_correctly(self):
        admin = AdminUserFactory()
        stage = StageFactory(code="BOYASH")
        batch = BatchFactory(created_by=admin)

        base = timezone.now() - timedelta(days=1)
        # 2 hour wait, 3 hour processing
        self._make_visit(
            batch, stage, admin,
            sent_at=base,
            accepted_at=base + timedelta(hours=2),
            completed_at=base + timedelta(hours=5),
        )

        result = AnalyticsService.dwell_time_by_stage(days=7)
        boyash = next(r for r in result if r["stage_code"] == "BOYASH")

        assert boyash["visits"] == 1
        assert boyash["avg_wait_minutes"] == pytest.approx(120.0, abs=1.0)
        assert boyash["avg_processing_minutes"] == pytest.approx(180.0, abs=1.0)

    def test_averages_multiple_visits(self):
        """Two batches through same stage — avg should be their mean."""
        admin = AdminUserFactory()
        stage = StageFactory(code="YUVISH")
        batch1 = BatchFactory(created_by=admin)
        batch2 = BatchFactory(created_by=admin)

        base = timezone.now() - timedelta(days=1)
        # batch1: 60 min wait
        self._make_visit(
            batch1, stage, admin,
            sent_at=base,
            accepted_at=base + timedelta(minutes=60),
            completed_at=base + timedelta(minutes=120),
        )
        # batch2: 120 min wait
        self._make_visit(
            batch2, stage, admin,
            sent_at=base,
            accepted_at=base + timedelta(minutes=120),
            completed_at=base + timedelta(minutes=180),
        )

        result = AnalyticsService.dwell_time_by_stage(days=7)
        yuvish = next(r for r in result if r["stage_code"] == "YUVISH")

        assert yuvish["visits"] == 2
        assert yuvish["avg_wait_minutes"] == pytest.approx(90.0, abs=1.0)  # (60+120)/2

    def test_max_wait_reported(self):
        admin = AdminUserFactory()
        stage = StageFactory(code="RAM")
        batch1 = BatchFactory(created_by=admin)
        batch2 = BatchFactory(created_by=admin)

        base = timezone.now() - timedelta(days=1)
        self._make_visit(batch1, stage, admin, base, base + timedelta(hours=1), base + timedelta(hours=2))
        self._make_visit(batch2, stage, admin, base, base + timedelta(hours=3), base + timedelta(hours=4))

        result = AnalyticsService.dwell_time_by_stage(days=7)
        ram = next(r for r in result if r["stage_code"] == "RAM")

        assert ram["max_wait_minutes"] == pytest.approx(180.0, abs=1.0)

    def test_excludes_transitions_outside_window(self):
        admin = AdminUserFactory()
        stage = StageFactory(code="SANFOR")
        batch = BatchFactory(created_by=admin)

        # Create a visit 40 days ago
        old_base = timezone.now() - timedelta(days=40)
        self._make_visit(
            batch, stage, admin,
            sent_at=old_base,
            accepted_at=old_base + timedelta(hours=1),
            completed_at=old_base + timedelta(hours=2),
        )

        # 30-day window should not include it
        result = AnalyticsService.dwell_time_by_stage(days=30)
        sanfor = next((r for r in result if r["stage_code"] == "SANFOR"), None)
        assert sanfor is None

    def test_sorted_worst_bottleneck_first(self):
        admin = AdminUserFactory()
        stage_fast = StageFactory(code="QC")
        stage_slow = StageFactory(code="BOYASH")
        batch_fast = BatchFactory(created_by=admin)
        batch_slow = BatchFactory(created_by=admin)

        base = timezone.now() - timedelta(days=1)
        self._make_visit(batch_fast, stage_fast, admin, base, base + timedelta(minutes=10), base + timedelta(minutes=60))
        self._make_visit(batch_slow, stage_slow, admin, base, base + timedelta(hours=5), base + timedelta(hours=6))

        result = AnalyticsService.dwell_time_by_stage(days=7)
        # BOYASH (300 min wait) should come before QC (10 min wait)
        codes = [r["stage_code"] for r in result]
        assert codes.index("BOYASH") < codes.index("QC")


# ---------------------------------------------------------------------------
# Dashboard API endpoints
# ---------------------------------------------------------------------------


@pytest.mark.django_db
class TestDashboardEndpoint:
    def test_unauthenticated_returns_401(self):
        resp = APIClient().get("/api/v1/dashboard/")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_returns_200_with_correct_shape(self, client_admin):
        client, user = client_admin
        StageFactory(code="BOYASH")
        BatchFactory(created_by=user)

        resp = client.get("/api/v1/dashboard/")
        assert resp.status_code == status.HTTP_200_OK

        assert "as_of" in resp.data
        assert "summary" in resp.data
        assert "stages" in resp.data

        summary = resp.data["summary"]
        assert "pending" in summary
        assert "in_transit" in summary
        assert "in_stage" in summary
        assert "total_active" in summary
        assert "completed_today" in summary
        assert "rejected_today" in summary

    def test_stage_shape(self, client_admin):
        client, user = client_admin
        StageFactory(code="BOYASH", name="Boyash")
        resp = client.get("/api/v1/dashboard/")
        stage = next(s for s in resp.data["stages"] if s["code"] == "BOYASH")
        assert "in_transit" in stage
        assert "in_stage" in stage
        assert "total" in stage

    def test_viewer_can_access(self, client_viewer):
        client, _ = client_viewer
        resp = client.get("/api/v1/dashboard/")
        assert resp.status_code == status.HTTP_200_OK


@pytest.mark.django_db
class TestBottleneckEndpoint:
    def test_unauthenticated_returns_401(self):
        resp = APIClient().get("/api/v1/dashboard/bottleneck/")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_returns_200_empty_when_no_data(self, client_admin):
        client, _ = client_admin
        resp = client.get("/api/v1/dashboard/bottleneck/")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_days_param_accepted(self, client_admin):
        client, _ = client_admin
        resp = client.get("/api/v1/dashboard/bottleneck/?days=7")
        assert resp.status_code == status.HTTP_200_OK

    def test_invalid_days_defaults_to_30(self, client_admin):
        client, _ = client_admin
        resp = client.get("/api/v1/dashboard/bottleneck/?days=abc")
        assert resp.status_code == status.HTTP_200_OK

    def test_days_clamped_to_365(self, client_admin):
        client, _ = client_admin
        # Should not raise, just clamp
        resp = client.get("/api/v1/dashboard/bottleneck/?days=9999")
        assert resp.status_code == status.HTTP_200_OK

    def test_result_shape(self, client_admin):
        client, user = client_admin
        stage = StageFactory(code="BOYASH", is_active=True)
        batch = BatchFactory(created_by=user)

        base = timezone.now() - timedelta(hours=12)
        t_send = BatchService.send_to_stage(batch, stage, user)
        _set_ts(t_send, base)
        batch.refresh_from_db()
        t_accept = BatchService.accept_at_stage(batch, user)
        _set_ts(t_accept, base + timedelta(hours=1))
        batch.refresh_from_db()
        t_complete = BatchService.complete_at_stage(batch, user)
        _set_ts(t_complete, base + timedelta(hours=3))

        resp = client.get("/api/v1/dashboard/bottleneck/?days=7")
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1

        entry = resp.data[0]
        assert entry["stage_code"] == "BOYASH"
        assert "visits" in entry
        assert "avg_wait_minutes" in entry
        assert "max_wait_minutes" in entry
        assert "avg_processing_minutes" in entry

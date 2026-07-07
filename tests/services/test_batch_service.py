"""
Unit tests for BatchService.

Each test covers a single method + one scenario (happy path or error).
Tests are grouped by method for readability.

Convention:
    test_<method>_<scenario>
"""

import pytest

from apps.core.models import Batch, BatchTransition
from apps.services.batch_service import BatchService
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError
from tests.factories import BatchFactory


# ===========================================================================
# send_to_stage
# ===========================================================================


@pytest.mark.django_db
class TestSendToStage:
    def test_from_pending_creates_transition(self, pending_batch, stage_boyash, admin_user):
        transition = BatchService.send_to_stage(pending_batch, stage_boyash, admin_user)

        assert transition.action == BatchTransition.Action.SEND
        assert transition.from_stage is None  # was not at any stage yet
        assert transition.to_stage == stage_boyash
        assert transition.actor == admin_user

    def test_from_pending_updates_batch(self, pending_batch, stage_boyash, admin_user):
        BatchService.send_to_stage(pending_batch, stage_boyash, admin_user)

        pending_batch.refresh_from_db()
        assert pending_batch.status == Batch.Status.IN_TRANSIT
        assert pending_batch.current_stage == stage_boyash

    def test_from_in_stage_is_allowed(self, in_stage_batch, stage_yuvish, operator_user):
        """Operator finishes at one stage and sends forward."""
        transition = BatchService.send_to_stage(in_stage_batch, stage_yuvish, operator_user)

        assert transition.action == BatchTransition.Action.SEND
        in_stage_batch.refresh_from_db()
        assert in_stage_batch.status == Batch.Status.IN_TRANSIT
        assert in_stage_batch.current_stage == stage_yuvish

    def test_from_in_transit_raises(self, in_transit_batch, stage_yuvish, admin_user):
        """Can't send a batch that is already in transit."""
        with pytest.raises(BatchTransitionError, match="in_transit"):
            BatchService.send_to_stage(in_transit_batch, stage_yuvish, admin_user)

    def test_from_completed_raises(self, db, admin_user, stage_boyash):
        batch = BatchFactory(status=Batch.Status.COMPLETED, created_by=admin_user)
        with pytest.raises(BatchTransitionError):
            BatchService.send_to_stage(batch, stage_boyash, admin_user)

    def test_saves_notes(self, pending_batch, stage_boyash, admin_user):
        transition = BatchService.send_to_stage(
            pending_batch, stage_boyash, admin_user, notes="Shoshilinch!"
        )
        assert transition.notes == "Shoshilinch!"

    def test_previous_stage_recorded_as_from_stage(self, in_stage_batch, stage_yuvish, operator_user):
        previous_stage = in_stage_batch.current_stage
        transition = BatchService.send_to_stage(in_stage_batch, stage_yuvish, operator_user)
        assert transition.from_stage == previous_stage


# ===========================================================================
# accept_at_stage
# ===========================================================================


@pytest.mark.django_db
class TestAcceptAtStage:
    def test_happy_path(self, in_transit_batch, operator_user):
        transition = BatchService.accept_at_stage(in_transit_batch, operator_user)

        assert transition.action == BatchTransition.Action.ACCEPT
        assert transition.from_stage == in_transit_batch.current_stage
        assert transition.to_stage == in_transit_batch.current_stage  # stays at same stage

        in_transit_batch.refresh_from_db()
        assert in_transit_batch.status == Batch.Status.IN_STAGE

    def test_already_in_stage_raises(self, in_stage_batch, operator_user):
        with pytest.raises(BatchTransitionError, match="in_stage"):
            BatchService.accept_at_stage(in_stage_batch, operator_user)

    def test_pending_raises(self, pending_batch, operator_user):
        with pytest.raises(BatchTransitionError):
            BatchService.accept_at_stage(pending_batch, operator_user)

    def test_current_stage_unchanged(self, in_transit_batch, operator_user):
        stage_before = in_transit_batch.current_stage
        BatchService.accept_at_stage(in_transit_batch, operator_user)
        in_transit_batch.refresh_from_db()
        assert in_transit_batch.current_stage == stage_before


# ===========================================================================
# complete_at_stage
# ===========================================================================


@pytest.mark.django_db
class TestCompleteAtStage:
    def test_happy_path(self, in_stage_batch, operator_user):
        transition = BatchService.complete_at_stage(in_stage_batch, operator_user)

        assert transition.action == BatchTransition.Action.COMPLETE
        assert transition.to_stage is None  # not being sent anywhere yet

        in_stage_batch.refresh_from_db()
        # Back to PENDING — ready to be forwarded to next stage
        assert in_stage_batch.status == Batch.Status.PENDING

    def test_current_stage_preserved_after_complete(self, in_stage_batch, operator_user):
        """After completion batch stays at the stage (physically still there)."""
        stage = in_stage_batch.current_stage
        BatchService.complete_at_stage(in_stage_batch, operator_user)
        in_stage_batch.refresh_from_db()
        assert in_stage_batch.current_stage == stage

    def test_measurements_saved(self, in_stage_batch, operator_user):
        measurements = {"output_weight_kg": 143.5, "width_cm": 90, "grams_per_m2": 153}
        transition = BatchService.complete_at_stage(
            in_stage_batch, operator_user, measurements=measurements
        )
        assert transition.measurements == measurements

    def test_empty_measurements_default(self, in_stage_batch, operator_user):
        transition = BatchService.complete_at_stage(in_stage_batch, operator_user)
        assert transition.measurements == {}

    def test_not_in_stage_raises(self, in_transit_batch, operator_user):
        with pytest.raises(BatchTransitionError, match="IN_STAGE"):
            BatchService.complete_at_stage(in_transit_batch, operator_user)

    def test_pending_raises(self, pending_batch, operator_user):
        with pytest.raises(BatchTransitionError):
            BatchService.complete_at_stage(pending_batch, operator_user)


# ===========================================================================
# mark_completed
# ===========================================================================


@pytest.mark.django_db
class TestMarkCompleted:
    def test_from_in_stage(self, in_stage_batch, admin_user):
        BatchService.mark_completed(in_stage_batch, admin_user)
        in_stage_batch.refresh_from_db()
        assert in_stage_batch.status == Batch.Status.COMPLETED

    def test_from_pending(self, db, admin_user, stage_boyash):
        """Admin can finalize a batch that is PENDING (e.g. last stage done)."""
        batch = BatchFactory(
            status=Batch.Status.PENDING,
            current_stage=stage_boyash,
            created_by=admin_user,
        )
        BatchService.mark_completed(batch, admin_user)
        batch.refresh_from_db()
        assert batch.status == Batch.Status.COMPLETED

    def test_from_in_transit_raises(self, in_transit_batch, admin_user):
        with pytest.raises(BatchTransitionError):
            BatchService.mark_completed(in_transit_batch, admin_user)

    def test_transition_recorded(self, in_stage_batch, admin_user):
        transition = BatchService.mark_completed(
            in_stage_batch, admin_user,
            measurements={"final_weight_kg": 140},
            notes="Sifat tekshiruvidan o'tdi",
        )
        assert transition.action == BatchTransition.Action.COMPLETE
        assert transition.measurements == {"final_weight_kg": 140}


# ===========================================================================
# return_to_previous
# ===========================================================================


@pytest.mark.django_db
class TestReturnToPrevious:
    def test_from_in_stage(self, in_stage_batch, stage_boyash, operator_user):
        """Colour wrong — send back to BOYASH."""
        transition = BatchService.return_to_previous(
            in_stage_batch, stage_boyash, operator_user, reason="Rang noto'g'ri"
        )

        assert transition.action == BatchTransition.Action.RETURN
        assert transition.to_stage == stage_boyash
        assert transition.notes == "Rang noto'g'ri"

        in_stage_batch.refresh_from_db()
        assert in_stage_batch.status == Batch.Status.IN_TRANSIT
        assert in_stage_batch.current_stage == stage_boyash

    def test_from_in_transit(self, in_transit_batch, stage_boyash, admin_user):
        """Redirect a batch that was sent to wrong stage."""
        transition = BatchService.return_to_previous(
            in_transit_batch, stage_boyash, admin_user
        )
        assert transition.action == BatchTransition.Action.RETURN

    def test_from_pending_raises(self, pending_batch, stage_boyash, operator_user):
        with pytest.raises(BatchTransitionError):
            BatchService.return_to_previous(pending_batch, stage_boyash, operator_user)

    def test_original_stage_recorded(self, in_stage_batch, stage_boyash, operator_user):
        original_stage = in_stage_batch.current_stage
        transition = BatchService.return_to_previous(in_stage_batch, stage_boyash, operator_user)
        assert transition.from_stage == original_stage


# ===========================================================================
# reject
# ===========================================================================


@pytest.mark.django_db
class TestReject:
    def test_from_in_stage(self, in_stage_batch, operator_user):
        BatchService.reject(in_stage_batch, operator_user, reason="Qora dog'")
        in_stage_batch.refresh_from_db()
        assert in_stage_batch.status == Batch.Status.REJECTED

    def test_from_pending(self, pending_batch, admin_user):
        BatchService.reject(pending_batch, admin_user)
        pending_batch.refresh_from_db()
        assert pending_batch.status == Batch.Status.REJECTED

    def test_from_in_transit(self, in_transit_batch, admin_user):
        BatchService.reject(in_transit_batch, admin_user)
        in_transit_batch.refresh_from_db()
        assert in_transit_batch.status == Batch.Status.REJECTED

    def test_reject_completed_raises(self, db, admin_user):
        batch = BatchFactory(status=Batch.Status.COMPLETED, created_by=admin_user)
        with pytest.raises(BatchAlreadyProcessedError, match="completed"):
            BatchService.reject(batch, admin_user)

    def test_reject_already_rejected_raises(self, db, admin_user):
        batch = BatchFactory(status=Batch.Status.REJECTED, created_by=admin_user)
        with pytest.raises(BatchAlreadyProcessedError):
            BatchService.reject(batch, admin_user)

    def test_reason_saved_in_notes(self, in_stage_batch, operator_user):
        transition = BatchService.reject(in_stage_batch, operator_user, reason="Teshik")
        assert transition.notes == "Teshik"

    def test_transition_action_is_reject(self, in_stage_batch, operator_user):
        transition = BatchService.reject(in_stage_batch, operator_user)
        assert transition.action == BatchTransition.Action.REJECT


# ===========================================================================
# Audit log integrity
# ===========================================================================


@pytest.mark.django_db
class TestAuditLog:
    def test_full_lifecycle_creates_transitions(
        self, pending_batch, stage_boyash, stage_yuvish, admin_user, operator_user
    ):
        """Happy-path walkthrough: create → send → accept → complete → send → accept → finalize."""
        svc = BatchService

        svc.send_to_stage(pending_batch, stage_boyash, admin_user)
        svc.accept_at_stage(pending_batch, operator_user)
        svc.complete_at_stage(pending_batch, operator_user, measurements={"output_weight_kg": 16.5})
        svc.send_to_stage(pending_batch, stage_yuvish, operator_user)
        svc.accept_at_stage(pending_batch, operator_user)
        svc.mark_completed(pending_batch, admin_user, measurements={"final_weight_kg": 16.0})

        transitions = list(pending_batch.transitions.order_by("timestamp"))
        actions = [t.action for t in transitions]

        assert actions == [
            BatchTransition.Action.SEND,
            BatchTransition.Action.ACCEPT,
            BatchTransition.Action.COMPLETE,
            BatchTransition.Action.SEND,
            BatchTransition.Action.ACCEPT,
            BatchTransition.Action.COMPLETE,
        ]

        pending_batch.refresh_from_db()
        assert pending_batch.status == Batch.Status.COMPLETED

    def test_each_method_creates_exactly_one_transition(
        self, pending_batch, stage_boyash, admin_user, operator_user
    ):
        assert pending_batch.transitions.count() == 0
        BatchService.send_to_stage(pending_batch, stage_boyash, admin_user)
        assert pending_batch.transitions.count() == 1
        BatchService.accept_at_stage(pending_batch, operator_user)
        assert pending_batch.transitions.count() == 2

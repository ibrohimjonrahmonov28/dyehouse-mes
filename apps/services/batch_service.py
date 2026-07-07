"""
BatchService — all batch state-transition logic lives here.

Design decisions:
- Static methods: no instance state needed; makes calling clean (BatchService.send_to_stage(...))
- @transaction.atomic on every method: each action is atomic — either the
  BatchTransition row AND the Batch update both commit, or neither does.
  (ATOMIC_REQUESTS in settings gives a second safety net at the HTTP level.)
- No Django signals: callers know exactly what happens after a transition.
  Signals would scatter side-effect logic across the codebase.
- Batch.save(update_fields=[...]): only touch the columns we actually changed —
  avoids race conditions with concurrent updates to other fields.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from apps.core.models import Batch, BatchTransition, Stage
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError

if TYPE_CHECKING:
    from apps.accounts.models import User


class BatchService:

    # ------------------------------------------------------------------
    # intake  (yangi partiyani OCHMA ga qabul qilish)
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def intake(
        batch: Batch,
        stage: Stage,
        actor: "User",
    ) -> BatchTransition:
        """Yangi yaratilgan partiyani qabul (intake) bo'limiga joylashtirish.

        Faqat PENDING + current_stage=None holat uchun.
        Send/transit bosqichisiz to'g'ridan-to'g'ri IN_STAGE ga o'tkazadi —
        chunki partiya fabrika omborida yaratilgan, jo'natilmagan.
        """
        if batch.status != Batch.Status.PENDING or batch.current_stage is not None:
            raise BatchTransitionError(
                f"'{batch.code}' intake faqat yangi (PENDING, bosqichsiz) partiya uchun."
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.ACCEPT,
            from_stage=None,
            to_stage=stage,
            actor=actor,
            notes="Avtomatik qabul (yaratildi)",
        )

        batch.status = Batch.Status.IN_STAGE
        batch.current_stage = stage
        batch.save(update_fields=["status", "current_stage"])

        return transition

    # ------------------------------------------------------------------
    # send_to_stage
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def send_to_stage(
        batch: Batch,
        to_stage: Stage,
        actor: User,
        notes: str = "",
    ) -> BatchTransition:
        """Send a batch to a stage. Operator at that stage must accept it.

        Allowed from: PENDING, IN_STAGE
        Next status:  IN_TRANSIT (to_stage is now current_stage)

        Trade-off: we update current_stage immediately on send (not on accept).
        This means IN_TRANSIT batches show the *destination* stage, not the
        origin. This is intentional — it answers "what is waiting at BOYASH?"
        more naturally than "what left PENDING for somewhere?"
        """
        allowed = {Batch.Status.PENDING, Batch.Status.IN_STAGE}
        if batch.status not in allowed:
            raise BatchTransitionError(
                f"'{batch.code}' cannot be sent: current status is '{batch.status}'. "
                f"Allowed statuses: {sorted(s.value for s in allowed)}"
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.SEND,
            from_stage=batch.current_stage,
            to_stage=to_stage,
            actor=actor,
            notes=notes,
        )

        batch.status = Batch.Status.IN_TRANSIT
        batch.current_stage = to_stage
        batch.save(update_fields=["status", "current_stage"])

        return transition

    # ------------------------------------------------------------------
    # accept_at_stage
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def accept_at_stage(
        batch: Batch,
        actor: User,
        notes: str = "",
    ) -> BatchTransition:
        """Accept a batch that arrived at the current stage.

        Allowed from: IN_TRANSIT
        Next status:  IN_STAGE

        The time between SEND and ACCEPT is the "wait time" for bottleneck analytics.
        """
        if batch.status != Batch.Status.IN_TRANSIT:
            raise BatchTransitionError(
                f"'{batch.code}' cannot be accepted: status is '{batch.status}'. "
                f"Must be IN_TRANSIT."
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.ACCEPT,
            from_stage=batch.current_stage,
            to_stage=batch.current_stage,
            actor=actor,
            notes=notes,
        )

        batch.status = Batch.Status.IN_STAGE
        batch.save(update_fields=["status"])

        return transition

    # ------------------------------------------------------------------
    # complete_at_stage
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def complete_at_stage(
        batch: Batch,
        actor: User,
        measurements: dict | None = None,
        notes: str = "",
    ) -> BatchTransition:
        """Mark work at the current stage as done. Batch becomes PENDING again
        (ready to be sent to the next stage or finalized).

        Allowed from: IN_STAGE
        Next status:  PENDING  (current_stage stays — batch is physically still here)

        measurements example:
            {"output_weight_kg": 143.5, "width_cm": 90, "grams_per_m2": 153}

        The time between ACCEPT and COMPLETE is the "processing time" for analytics.
        """
        if batch.status != Batch.Status.IN_STAGE:
            raise BatchTransitionError(
                f"'{batch.code}' cannot be completed: status is '{batch.status}'. "
                f"Must be IN_STAGE."
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.COMPLETE,
            from_stage=batch.current_stage,
            to_stage=None,  # not being sent anywhere yet
            actor=actor,
            measurements=measurements or {},
            notes=notes,
        )

        batch.status = Batch.Status.PENDING
        batch.save(update_fields=["status"])

        return transition

    # ------------------------------------------------------------------
    # mark_completed
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def mark_completed(
        batch: Batch,
        actor: User,
        measurements: dict | None = None,
        notes: str = "",
    ) -> BatchTransition:
        """Finalize a batch — the entire production process is done.

        Allowed from: PENDING, IN_STAGE
        Next status:  COMPLETED

        Typically called after the last stage (UPAKOVKA) is finished.
        Once COMPLETED, no further transitions are possible.
        """
        allowed = {Batch.Status.PENDING, Batch.Status.IN_STAGE}
        if batch.status not in allowed:
            raise BatchTransitionError(
                f"'{batch.code}' cannot be finalized: status is '{batch.status}'. "
                f"Allowed: {sorted(s.value for s in allowed)}"
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.COMPLETE,
            from_stage=batch.current_stage,
            to_stage=None,
            actor=actor,
            measurements=measurements or {},
            notes=notes,
        )

        batch.status = Batch.Status.COMPLETED
        batch.save(update_fields=["status"])

        return transition

    # ------------------------------------------------------------------
    # return_to_previous
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def return_to_previous(
        batch: Batch,
        to_stage: Stage,
        actor: User,
        reason: str = "",
    ) -> BatchTransition:
        """Return a batch to any stage (e.g. color is wrong → back to BOYASH).

        Allowed from: IN_STAGE, IN_TRANSIT
        Next status:  IN_TRANSIT (operator at to_stage must accept)

        Note: 'return_to_previous' is the name from the design doc, but in
        practice the target stage doesn't have to be a previous one — an
        operator could send forward too. The name reflects the dominant use case.
        """
        allowed = {Batch.Status.IN_STAGE, Batch.Status.IN_TRANSIT}
        if batch.status not in allowed:
            raise BatchTransitionError(
                f"'{batch.code}' cannot be returned: status is '{batch.status}'. "
                f"Allowed: {sorted(s.value for s in allowed)}"
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.RETURN,
            from_stage=batch.current_stage,
            to_stage=to_stage,
            actor=actor,
            notes=reason,
        )

        batch.status = Batch.Status.IN_TRANSIT
        batch.current_stage = to_stage
        batch.save(update_fields=["status", "current_stage"])

        return transition

    # ------------------------------------------------------------------
    # reject
    # ------------------------------------------------------------------

    @staticmethod
    @transaction.atomic
    def reject(
        batch: Batch,
        actor: User,
        reason: str = "",
    ) -> BatchTransition:
        """Mark a batch as rejected (brak).

        Allowed from: any status except COMPLETED and REJECTED
        Next status:  REJECTED (terminal — no further transitions)
        """
        terminal = {Batch.Status.COMPLETED, Batch.Status.REJECTED}
        if batch.status in terminal:
            raise BatchAlreadyProcessedError(
                f"'{batch.code}' is already {batch.status} and cannot be rejected."
            )

        transition = BatchTransition.objects.create(
            batch=batch,
            action=BatchTransition.Action.REJECT,
            from_stage=batch.current_stage,
            to_stage=None,
            actor=actor,
            notes=reason,
        )

        batch.status = Batch.Status.REJECTED
        batch.save(update_fields=["status"])

        return transition

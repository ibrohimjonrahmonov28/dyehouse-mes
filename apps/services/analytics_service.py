"""
AnalyticsService — read-only aggregations for the dashboard.

Two concerns:
  1. Stage summary  — how many batches are WHERE right now  (cheap, runs on every dashboard load)
  2. Dwell time     — how long batches WAIT vs are PROCESSED per stage (heavier, cached later)

Dwell time approach:
  For each ACCEPT transition  → find the preceding SEND  (same batch, same stage, earlier ts)
                                → diff = wait time (batch was IN_TRANSIT)
  For each COMPLETE transition → find the preceding ACCEPT (same batch, same stage, earlier ts)
                                → diff = processing time (batch was IN_STAGE)

This uses correlated Subqueries so it runs in one pass per query and works on
both SQLite (tests) and PostgreSQL (prod) without raw SQL.
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Count, DateTimeField, Q, Subquery, OuterRef
from django.utils import timezone

from apps.core.models import Batch, BatchTransition, Stage


class AnalyticsService:

    # ------------------------------------------------------------------
    # Stage summary — current snapshot
    # ------------------------------------------------------------------

    @staticmethod
    def stage_summary() -> list[dict]:
        """Per-stage count of IN_TRANSIT and IN_STAGE batches.

        Includes all active stages, even those with zero batches — so the
        dashboard always shows the full floor layout.
        """
        stages = (
            Stage.objects.filter(is_active=True)
            .annotate(
                in_transit_count=Count(
                    "current_batches",
                    filter=Q(current_batches__status=Batch.Status.IN_TRANSIT),
                ),
                in_stage_count=Count(
                    "current_batches",
                    filter=Q(current_batches__status=Batch.Status.IN_STAGE),
                ),
            )
            .order_by("order", "name")
        )
        return [
            {
                "code": s.code,
                "name": s.name,
                "in_transit": s.in_transit_count,
                "in_stage": s.in_stage_count,
                "total": s.in_transit_count + s.in_stage_count,
            }
            for s in stages
        ]

    # ------------------------------------------------------------------
    # Overall summary — single-query aggregate
    # ------------------------------------------------------------------

    @staticmethod
    def overall_summary() -> dict:
        """Aggregate counts across all statuses + today's completed/rejected."""
        today = timezone.now().date()

        agg = Batch.objects.aggregate(
            pending=Count("id", filter=Q(status=Batch.Status.PENDING)),
            in_transit=Count("id", filter=Q(status=Batch.Status.IN_TRANSIT)),
            in_stage=Count("id", filter=Q(status=Batch.Status.IN_STAGE)),
            completed_total=Count("id", filter=Q(status=Batch.Status.COMPLETED)),
            rejected_total=Count("id", filter=Q(status=Batch.Status.REJECTED)),
        )

        # "Today" = batches whose final transition happened today.
        # Distinct is needed because one batch can have multiple transitions today.
        completed_today = (
            Batch.objects.filter(
                status=Batch.Status.COMPLETED,
                transitions__action=BatchTransition.Action.COMPLETE,
                transitions__timestamp__date=today,
            )
            .distinct()
            .count()
        )
        rejected_today = (
            Batch.objects.filter(
                status=Batch.Status.REJECTED,
                transitions__action=BatchTransition.Action.REJECT,
                transitions__timestamp__date=today,
            )
            .distinct()
            .count()
        )

        return {
            "pending": agg["pending"],
            "in_transit": agg["in_transit"],
            "in_stage": agg["in_stage"],
            "completed_total": agg["completed_total"],
            "rejected_total": agg["rejected_total"],
            "completed_today": completed_today,
            "rejected_today": rejected_today,
            "total_active": agg["pending"] + agg["in_transit"] + agg["in_stage"],
        }

    # ------------------------------------------------------------------
    # Dwell time — bottleneck analytics
    # ------------------------------------------------------------------

    @staticmethod
    def dwell_time_by_stage(days: int = 30) -> list[dict]:
        """Average wait time and processing time per stage over the last N days.

        wait_minutes      — time batch spent IN_TRANSIT (SEND → ACCEPT)
        processing_minutes — time batch spent IN_STAGE  (ACCEPT → COMPLETE)

        Both are averaged across all visits to a stage in the window.
        Results are sorted by avg_wait_minutes descending — worst bottleneck first.

        Works on SQLite (tests) and PostgreSQL (prod) via correlated Subqueries.
        """
        since = timezone.now() - timedelta(days=days)

        # Correlated subquery: for each ACCEPT, find timestamp of the most recent
        # preceding SEND that sent this batch TO this same stage.
        preceding_send_ts = Subquery(
            BatchTransition.objects.filter(
                batch_id=OuterRef("batch_id"),
                to_stage_id=OuterRef("from_stage_id"),  # SEND.to_stage == ACCEPT.from_stage
                action=BatchTransition.Action.SEND,
                timestamp__lt=OuterRef("timestamp"),
            )
            .order_by("-timestamp")
            .values("timestamp")[:1],
            output_field=DateTimeField(),
        )

        # Correlated subquery: for each COMPLETE, find timestamp of the most recent
        # preceding ACCEPT at this same stage.
        preceding_accept_ts = Subquery(
            BatchTransition.objects.filter(
                batch_id=OuterRef("batch_id"),
                from_stage_id=OuterRef("from_stage_id"),
                action=BatchTransition.Action.ACCEPT,
                timestamp__lt=OuterRef("timestamp"),
            )
            .order_by("-timestamp")
            .values("timestamp")[:1],
            output_field=DateTimeField(),
        )

        accepts = (
            BatchTransition.objects.filter(
                action=BatchTransition.Action.ACCEPT,
                timestamp__gte=since,
            )
            .select_related("from_stage")
            .annotate(send_ts=preceding_send_ts)
        )

        completes = (
            BatchTransition.objects.filter(
                action=BatchTransition.Action.COMPLETE,
                from_stage__isnull=False,
                timestamp__gte=since,
            )
            .select_related("from_stage")
            .annotate(accept_ts=preceding_accept_ts)
        )

        # Aggregate in Python — avoids DB-specific datetime arithmetic
        stage_data: dict[int, dict] = {}

        for t in accepts:
            if t.from_stage_id is None or t.send_ts is None:
                continue
            sid = t.from_stage_id
            entry = stage_data.setdefault(
                sid,
                {
                    "code": t.from_stage.code,
                    "name": t.from_stage.name,
                    "visits": 0,
                    "_waits": [],
                    "_processing": [],
                },
            )
            wait = (t.timestamp - t.send_ts).total_seconds() / 60
            entry["_waits"].append(wait)
            entry["visits"] += 1

        for t in completes:
            if t.from_stage_id is None or t.accept_ts is None:
                continue
            sid = t.from_stage_id
            entry = stage_data.setdefault(
                sid,
                {
                    "code": t.from_stage.code,
                    "name": t.from_stage.name,
                    "visits": 0,
                    "_waits": [],
                    "_processing": [],
                },
            )
            proc = (t.timestamp - t.accept_ts).total_seconds() / 60
            entry["_processing"].append(proc)

        def _avg(lst: list[float]) -> float | None:
            return round(sum(lst) / len(lst), 1) if lst else None

        def _max(lst: list[float]) -> float | None:
            return round(max(lst), 1) if lst else None

        result = [
            {
                "stage_code": d["code"],
                "stage_name": d["name"],
                "visits": d["visits"],
                "avg_wait_minutes": _avg(d["_waits"]),
                "max_wait_minutes": _max(d["_waits"]),
                "avg_processing_minutes": _avg(d["_processing"]),
            }
            for d in stage_data.values()
        ]

        return sorted(result, key=lambda x: -(x["avg_wait_minutes"] or 0))

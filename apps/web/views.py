"""
Server-side rendered views using session auth (not JWT).

Session auth + HTMX is the right choice for browser-based pages:
  - No token management in JS
  - Standard Django CSRF protection works out of the box
  - HTMX partials update page sections without full reload

JWT (simplejwt) remains for the REST API (/api/v1/).
"""

from __future__ import annotations

import io

import qrcode
import qrcode.constants
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import TemplateView

from django.db.models import Q, Sum, Count
from django.db.models import Prefetch

from apps.core.models import Batch, BatchTransition, Qozon, QozonSession, Stage
from apps.services.analytics_service import AnalyticsService
from apps.services.batch_service import BatchService
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError

_TRANSITION_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)

LOGIN_URL = "/login/"

# Bo'lim kodlari — magic string'lardan qochish uchun
STAGE_BOYASH = "BOYASH"
STAGE_OCHMA = "OCHMA"
STAGE_QC = "QC"
STAGE_UPAKOVKA = "UPAKOVKA"


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


class LoginView(View):
    def get(self, request):
        if request.user.is_authenticated:
            return redirect("dashboard")
        return render(request, "pages/login.html")

    def post(self, request):
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            return redirect(request.GET.get("next", "/dashboard/"))
        return render(request, "pages/login.html", {"error": "Noto'g'ri login yoki parol"})


class LogoutView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def post(self, request):
        logout(request)
        return redirect("login")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


class DashboardView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def get(self, request):
        # Operator (bot ishchisi) — faqat o'z bo'limiga yo'naltiriladi
        if request.user.stage_id and not request.user.can_manage_web:  # type: ignore[union-attr]
            return redirect(f"/batches/?stage={request.user.stage.code}")  # type: ignore[union-attr]
        return render(request, "pages/dashboard.html", {
            "summary": AnalyticsService.overall_summary(),
            "stages": AnalyticsService.stage_summary(),
        })


# ---------------------------------------------------------------------------
# Batch list
# ---------------------------------------------------------------------------


class BatchListView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def get(self, request):
        user_stage = getattr(request.user, "stage", None)
        stage_locked = user_stage is not None and not request.user.can_manage_web  # type: ignore[union-attr]

        status_filter = request.GET.get("status", "")
        stage_filter = user_stage.code if stage_locked else request.GET.get("stage", "")
        search = request.GET.get("q", "").strip()
        created_code = request.GET.get("created", "")

        transit_batches = None   # qizil — qabul kutilmoqda
        pending_batches = None   # yashil — tayyor, jo'natish kerak
        queue_batches   = None   # sariq — qabul qilindi, qozonga kutmoqda (BOYASH)
        vat_batches     = None   # binafsha — qozonda jarayon bormoqda (BOYASH)

        if stage_locked:
            base = Batch.objects.select_related("current_stage").filter(
                current_stage__code=stage_filter
            ).order_by("-created_at")
            if search:
                base = base.filter(
                    Q(code__icontains=search) | Q(customer__icontains=search)
                )
            transit_batches = base.filter(status=Batch.Status.IN_TRANSIT)
            pending_batches = base.filter(status=Batch.Status.PENDING)

            if stage_filter == STAGE_BOYASH:
                # BOYASH: in_stage ni ikki guruhga ajrat
                in_stage = base.filter(status=Batch.Status.IN_STAGE).select_related(
                    "qozon_session__qozon"
                )
                queue_batches = in_stage.filter(
                    qozon_session__isnull=False,
                    qozon_session__qozon__isnull=True,
                )
                vat_batches = in_stage.filter(
                    qozon_session__qozon__isnull=False,
                )
                batches = in_stage.filter(qozon_session__isnull=True)
            else:
                batches = base.filter(status=Batch.Status.IN_STAGE)
        else:
            qs = Batch.objects.select_related("current_stage").order_by("-created_at")
            if status_filter:
                qs = qs.filter(status=status_filter)
            if stage_filter:
                qs = qs.filter(current_stage__code=stage_filter)
            if search:
                qs = qs.filter(
                    Q(code__icontains=search) | Q(customer__icontains=search)
                )
            batches = qs[:200]

        return render(
            request,
            "pages/batch_list.html",
            {
                "batches": batches,
                "transit_batches": transit_batches,
                "pending_batches": pending_batches,
                "queue_batches": queue_batches,
                "vat_batches": vat_batches,
                "stages": Stage.objects.filter(is_active=True).order_by("order", "name"),
                "status_filter": status_filter,
                "stage_filter": stage_filter,
                "search": search,
                "status_choices": Batch.Status.choices,
                "stage_locked": stage_locked,
                "user_stage": user_stage,
                "created_code": created_code,
            },
        )


# ---------------------------------------------------------------------------
# Batch detail
# ---------------------------------------------------------------------------


class BatchDetailView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def get(self, request, pk: int):
        batch = get_object_or_404(
            Batch.objects.select_related("current_stage", "created_by"), pk=pk
        )
        # Bo'limga biriktirilgan operator faqat o'z bo'limidagi partiyani ko'ra oladi
        user_stage = getattr(request.user, "stage", None)
        if user_stage and not request.user.can_manage_web:  # type: ignore[union-attr]
            if batch.current_stage_id != user_stage.pk:
                return redirect(f"/batches/?stage={user_stage.code}")

        return render(
            request,
            "pages/batch_detail.html",
            {
                "batch": batch,
                "transitions": batch.transitions.select_related(
                    "from_stage", "to_stage", "actor"
                ).order_by("timestamp"),
                "stages": Stage.objects.filter(is_active=True).order_by("order", "name"),
                "qozonlar": Qozon.objects.filter(is_active=True).order_by("-capacity_kg", "name"),
                "occupied_qozon_ids": set(
                    QozonSession.objects.filter(qozon__isnull=False).values_list("qozon_id", flat=True)
                ),
            },
        )


# ---------------------------------------------------------------------------
# Batch create (admin + OCHMA operator)
# ---------------------------------------------------------------------------


def _user_stage_code(user) -> str:
    """Foydalanuvchi bo'lim kodini qaytaradi, bo'lmasa bo'sh satr."""
    stage = getattr(user, "stage", None)
    return stage.code if stage else ""


def _can_create(user) -> bool:
    """Superadmin, admin yoki OCHMA operatori partiya yarata oladi."""
    return user.can_manage_web or _user_stage_code(user) == STAGE_OCHMA


class BatchCreateView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def get(self, request):
        if not _can_create(request.user):  # type: ignore[arg-type]
            return redirect("dashboard")
        return render(request, "pages/batch_create.html", {
            "stages": Stage.objects.filter(is_active=True).order_by("name"),
            "zakaz_turi_choices": Batch.ZakazTuri.choices,
        })

    def post(self, request):
        if not _can_create(request.user):  # type: ignore[arg-type]
            return redirect("dashboard")

        def _str(key: str) -> str:
            return request.POST.get(key, "").strip()

        def _int(key: str) -> int | None:
            val = request.POST.get(key, "").strip()
            try:
                return int(val) if val else None
            except ValueError:
                return None

        zakaz_turi_val = _str("zakaz_turi")
        if zakaz_turi_val not in Batch.ZakazTuri.values:
            zakaz_turi_val = Batch.ZakazTuri.HA

        data = {
            "code": _str("code"),
            "artikul": _str("artikul"),
            "customer": _str("customer"),
            "color_code": _str("color_code"),
            "fabric_type": _str("fabric_type"),
            "weight_kg": _str("weight_kg"),
            "zakaz_turi": zakaz_turi_val,
            # Mato
            "en_sm": _int("en_sm"),
            "gramaj": _int("gramaj"),
            "rolik_soni": _int("rolik_soni") or 1,
            "rang_tuni": _str("rang_tuni"),
            # Ip
            "pus_fein": _str("pus_fein"),
            "lot": _str("lot"),
            "ip_turu": _str("ip_turu"),
            "ip_takribi": _str("ip_takribi"),
            "ip_uzunluk": _str("ip_uzunluk"),
            # Jarayon
            "jarayon": _str("jarayon"),
            "diqqat": _str("diqqat"),
        }
        errors: dict[str, str] = {}

        for field in ("code", "customer", "weight_kg"):
            if not data[field]:
                errors[field] = "Majburiy maydon"

        if data["weight_kg"] and not errors.get("weight_kg"):
            try:
                float(data["weight_kg"])
            except ValueError:
                errors["weight_kg"] = "Son kiriting"

        if data["code"] and Batch.objects.filter(code=data["code"]).exists():
            errors["code"] = f"'{data['code']}' kodi allaqachon mavjud"

        if errors:
            return render(
                request, "pages/batch_create.html", {
                    "errors": errors,
                    "values": data,
                    "zakaz_turi_choices": Batch.ZakazTuri.choices,
                }
            )

        rasm = request.FILES.get("rasm") or None
        batch = Batch.objects.create(**data, rasm=rasm, created_by=request.user)

        # Yangi partiyani avtomatik OCHMA bo'limiga joylashtirish
        try:
            ochma = Stage.objects.get(code="OCHMA", is_active=True)
            BatchService.intake(batch, ochma, request.user)  # type: ignore[arg-type]
        except Stage.DoesNotExist:
            pass  # OCHMA bo'lmasa PENDING qoladi

        # Karta sahifasiga redirect — chop etishga tayyor
        return redirect(f"/batches/{batch.pk}/karta/")


# ---------------------------------------------------------------------------
# Batch edit (admin + OCHMA operator)
# ---------------------------------------------------------------------------


class BatchEditView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def get(self, request, pk: int):
        if not _can_create(request.user):  # type: ignore[arg-type]
            return redirect("dashboard")
        batch = get_object_or_404(Batch, pk=pk)
        return render(request, "pages/batch_edit.html", {"batch": batch})

    def post(self, request, pk: int):
        if not _can_create(request.user):  # type: ignore[arg-type]
            return redirect("dashboard")
        batch = get_object_or_404(Batch, pk=pk)

        def _str(key: str) -> str:
            return request.POST.get(key, "").strip()

        def _int(key: str) -> int | None:
            val = request.POST.get(key, "").strip()
            try:
                return int(val) if val else None
            except ValueError:
                return None

        batch.artikul = _str("artikul")
        batch.customer = _str("customer")
        batch.color_code = _str("color_code")
        batch.fabric_type = _str("fabric_type")
        batch.rang_tuni = _str("rang_tuni")
        batch.en_sm = _int("en_sm")
        batch.gramaj = _int("gramaj")
        batch.rolik_soni = _int("rolik_soni") or 1
        batch.pus_fein = _str("pus_fein")
        batch.lot = _str("lot")
        batch.ip_turu = _str("ip_turu")
        batch.ip_takribi = _str("ip_takribi")
        batch.ip_uzunluk = _str("ip_uzunluk")
        batch.jarayon = _str("jarayon")
        batch.diqqat = _str("diqqat")

        weight = _str("weight_kg")
        if weight:
            try:
                batch.weight_kg = float(weight)
            except ValueError:
                pass

        if request.FILES.get("rasm"):
            batch.rasm = request.FILES["rasm"]

        batch.save()
        return redirect(f"/batches/{pk}/")


# ---------------------------------------------------------------------------
# HTMX action views — return partial HTML, not full pages
# ---------------------------------------------------------------------------


def _status_partial(
    request, batch: Batch, message: str = "", error: str = ""
) -> HttpResponse:
    """Re-render the batch status section after any action."""
    batch.refresh_from_db()
    return render(
        request,
        "htmx/batch_status.html",
        {
            "batch": batch,
            "stages": Stage.objects.filter(is_active=True).order_by("order", "name"),
            "qozonlar": Qozon.objects.filter(is_active=True).order_by("-capacity_kg", "name"),
            "occupied_qozon_ids": set(
                QozonSession.objects.filter(qozon__isnull=False).values_list("qozon_id", flat=True)
            ),
            "message": message,
            "error": error,
        },
    )


def _auto_send_to_qc(batch: Batch, actor) -> str:
    """Bosqich tugagach avtomatik QC ga jo'natish.
    QC va UPAKOVKA bosqichlari uchun chaqirilmaydi."""
    if not batch.current_stage:
        return ""
    if batch.current_stage.code in (STAGE_QC, STAGE_UPAKOVKA):
        return ""
    try:
        qc = Stage.objects.get(code=STAGE_QC, is_active=True)
        BatchService.send_to_stage(batch, qc, actor, notes="Avtomatik QC ga jo'natildi")
        return qc.name
    except Exception:
        return ""


def _cleanup_qozon_session(batch: Batch) -> None:
    """Partiya BOYASH bo'limini tark etsa qozon sessiyasini o'chirish."""
    try:
        batch.qozon_session.delete()
    except Exception:
        pass


def _operator_redirect(request) -> "HttpResponse | None":
    """Operator uchun o'z bo'limi ro'yxatiga HX-Redirect qaytaradi."""
    user_stage = getattr(request.user, "stage", None)
    if user_stage and not request.user.can_manage_web:  # type: ignore[union-attr]
        resp = HttpResponse(status=204)
        resp["HX-Redirect"] = f"/batches/?stage={user_stage.code}"
        return resp
    return None


class BatchAcceptView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        try:
            BatchService.accept_at_stage(batch, request.user)  # type: ignore[arg-type]
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        # BOYASH bo'limiga qabul — qozon navbatiga qo'shish
        if batch.current_stage and batch.current_stage.code == STAGE_BOYASH:
            QozonSession.objects.get_or_create(batch=batch)
        if r := _operator_redirect(request):
            return r
        return _status_partial(request, batch, message=f"Qabul qilindi: {batch.code}")


class BatchSendView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        stage_id = request.POST.get("to_stage")
        if not stage_id:
            return _status_partial(request, batch, error="Bo'limni tanlang")

        to_stage = get_object_or_404(Stage, pk=stage_id, is_active=True)
        try:
            BatchService.send_to_stage(
                batch,
                to_stage,
                request.user,  # type: ignore[arg-type]
                notes=request.POST.get("notes", ""),
            )
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        _cleanup_qozon_session(batch)
        if r := _operator_redirect(request):
            return r
        return _status_partial(request, batch, message=f"Jo'natildi → {to_stage.name}")


class BatchQCOkView(LoginRequiredMixin, View):
    """QC → OK: avtomatik Upakovkaga jo'natadi."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        try:
            upakovka = Stage.objects.get(code=STAGE_UPAKOVKA, is_active=True)
        except Stage.DoesNotExist:
            return _status_partial(request, batch, error="Upakovka bo'limi topilmadi")
        try:
            BatchService.send_to_stage(batch, upakovka, request.user)  # type: ignore[arg-type]
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        _cleanup_qozon_session(batch)
        if r := _operator_redirect(request):
            return r
        return _status_partial(request, batch, message="OK → Upakovka")


class BatchCompleteStageView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        measurements: dict = {}
        for key in ("output_weight_kg", "width_cm", "grams_per_m2"):
            if val := request.POST.get(key):
                try:
                    measurements[key] = float(val)
                except ValueError:
                    pass
        try:
            BatchService.complete_at_stage(
                batch,
                request.user,  # type: ignore[arg-type]
                measurements=measurements,
                notes=request.POST.get("notes", ""),
            )
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        _cleanup_qozon_session(batch)
        qc_name = _auto_send_to_qc(batch, request.user)
        if r := _operator_redirect(request):
            return r
        msg = f"Bajarildi → {qc_name} ga jo'natildi" if qc_name else f"Bajarildi: {batch.code}"
        return _status_partial(request, batch, message=msg)


class BatchFinishView(LoginRequiredMixin, View):
    """Admin + Upakovka operatori partiyani yakunlaydi (COMPLETED)."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        is_upakovka = _user_stage_code(request.user) == STAGE_UPAKOVKA  # type: ignore[arg-type]
        if not request.user.can_manage_web and not is_upakovka:  # type: ignore[union-attr]
            return _status_partial(request, batch, error="Ruxsat yo'q")

        measurements: dict = {}
        for key in ("rulon_soni", "eni_sm", "gramaj", "final_weight_kg"):
            if val := request.POST.get(key):
                try:
                    measurements[key] = float(val)
                except ValueError:
                    pass
        try:
            BatchService.mark_completed(
                batch,
                request.user,  # type: ignore[arg-type]
                measurements=measurements,
                notes=request.POST.get("notes", ""),
            )
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        _cleanup_qozon_session(batch)
        if r := _operator_redirect(request):
            return r
        return _status_partial(request, batch, message=f"Yakunlandi: {batch.code}")


class BatchReturnView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        stage_id = request.POST.get("to_stage")
        if not stage_id:
            return _status_partial(request, batch, error="Bo'limni tanlang")

        to_stage = get_object_or_404(Stage, pk=stage_id, is_active=True)
        try:
            BatchService.return_to_previous(
                batch,
                to_stage,
                request.user,  # type: ignore[arg-type]
                reason=request.POST.get("reason", ""),
            )
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        _cleanup_qozon_session(batch)
        if r := _operator_redirect(request):
            return r
        return _status_partial(request, batch, message=f"Qaytarildi → {to_stage.name}")


class BatchRejectView(LoginRequiredMixin, View):
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        try:
            BatchService.reject(
                batch,
                request.user,  # type: ignore[arg-type]
                reason=request.POST.get("reason", ""),
            )
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        _cleanup_qozon_session(batch)
        if r := _operator_redirect(request):
            return r
        return _status_partial(request, batch, message=f"Brak: {batch.code}")


# ---------------------------------------------------------------------------
# Boyash — qozon (vat) tracking
# ---------------------------------------------------------------------------


class BatchQozonAssignView(LoginRequiredMixin, View):
    """BOYASH: partiyani navbatdan qozonga joylashtirish."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        from django.utils import timezone
        batch = get_object_or_404(Batch, pk=pk)
        qozon_id = request.POST.get("qozon_id")
        if not qozon_id:
            return _status_partial(request, batch, error="Qozonni tanlang")
        qozon = get_object_or_404(Qozon, pk=qozon_id, is_active=True)
        try:
            session = batch.qozon_session
        except Exception:
            return _status_partial(request, batch, error="Qozon sessiyasi topilmadi")
        if session.qozon is not None:
            return _status_partial(request, batch, error="Partiya allaqachon qozonda")
        # Tanlangan qozon band emasligini tekshirish
        if QozonSession.objects.filter(qozon=qozon).exclude(batch=batch).exists():
            return _status_partial(request, batch, error=f"{qozon.name} hozir band — boshqa qozon tanlang")
        session.qozon = qozon
        session.vat_since = timezone.now()
        session.save(update_fields=["qozon", "vat_since"])
        return _status_partial(request, batch, message=f"Qozonga joylashtirildi: {qozon.name}")


class BatchQozonDoneView(LoginRequiredMixin, View):
    """BOYASH: partiya qozondan chiqdi — bosqich yakunlandi."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        batch = get_object_or_404(Batch, pk=pk)
        try:
            batch.qozon_session.delete()
        except Exception:
            pass
        try:
            BatchService.complete_at_stage(batch, request.user)  # type: ignore[arg-type]
        except _TRANSITION_ERRORS as exc:
            return _status_partial(request, batch, error=str(exc))
        qc_name = _auto_send_to_qc(batch, request.user)
        if r := _operator_redirect(request):
            return r
        msg = f"Boyash yakunlandi → {qc_name} ga jo'natildi" if qc_name else "Boyash yakunlandi"
        return _status_partial(request, batch, message=msg)


class BoyashMonitorView(LoginRequiredMixin, View):
    """Admin: barcha qozonlar va navbat holati."""
    login_url = LOGIN_URL

    def get(self, request):
        if not request.user.can_manage_web:  # type: ignore[union-attr]
            return redirect("dashboard")
        qozonlar = Qozon.objects.filter(is_active=True).prefetch_related(
            "sessions__batch"
        ).order_by("-capacity_kg", "name")
        navbat = QozonSession.objects.filter(qozon=None).select_related(
            "batch"
        ).order_by("queue_since")
        return render(request, "pages/boyash_monitor.html", {
            "qozonlar": qozonlar,
            "navbat": navbat,
        })


# ---------------------------------------------------------------------------
# Braklar (rejected batches) — admin only
# ---------------------------------------------------------------------------


class BrakView(LoginRequiredMixin, View):
    """Admin: barcha brak bo'lgan partiyalar — qaysi bo'limdan, sabab, o'tgan bosqichlar."""
    login_url = LOGIN_URL

    def get(self, request):
        if not request.user.can_manage_web:  # type: ignore[union-attr]
            return redirect("dashboard")

        stage_filter = request.GET.get("stage", "")
        search = request.GET.get("q", "").strip()

        qs = (
            Batch.objects
            .filter(status=Batch.Status.REJECTED)
            .select_related("current_stage", "created_by")
            .prefetch_related(
                Prefetch(
                    "transitions",
                    queryset=BatchTransition.objects.select_related(
                        "from_stage", "to_stage", "actor"
                    ).order_by("timestamp"),
                    to_attr="all_transitions",
                )
            )
            .order_by("-created_at")
        )

        if search:
            qs = qs.filter(
                Q(code__icontains=search) | Q(customer__icontains=search)
            )

        # Bo'lim filtrasi — brak qilingan bo'lim bo'yicha
        if stage_filter:
            reject_ids = BatchTransition.objects.filter(
                action=BatchTransition.Action.REJECT,
                from_stage__code=stage_filter,
            ).values_list("batch_id", flat=True)
            qs = qs.filter(pk__in=reject_ids)

        batches = list(qs[:300])

        # Har bir partiya uchun: brak transitioni + o'tgan bosqichlar
        for batch in batches:
            batch.reject_tr = None
            path = []
            seen = set()
            for t in batch.all_transitions:
                if t.action == BatchTransition.Action.REJECT:
                    batch.reject_tr = t
                elif t.action == BatchTransition.Action.ACCEPT:
                    # intake: from_stage=None, to_stage=bosqich
                    stage = t.from_stage or t.to_stage
                    if stage and stage.code not in seen:
                        path.append(stage.name)
                        seen.add(stage.code)
            batch.stages_path = path

        # Umumiy statistika (filtrsiz — jami)
        stats = Batch.objects.filter(status=Batch.Status.REJECTED).aggregate(
            total_count=Count("id"),
            total_weight=Sum("weight_kg"),
        )

        # Bo'limlar bo'yicha brak soni
        stage_stats = (
            BatchTransition.objects
            .filter(action=BatchTransition.Action.REJECT, from_stage__isnull=False)
            .values("from_stage__name", "from_stage__code")
            .annotate(count=Count("id"))
            .order_by("-count")
        )

        return render(request, "pages/braklar.html", {
            "batches": batches,
            "stages": Stage.objects.filter(is_active=True).order_by("order", "name"),
            "stage_filter": stage_filter,
            "search": search,
            "stats": stats,
            "stage_stats": stage_stats,
        })


# ---------------------------------------------------------------------------
# QR code
# ---------------------------------------------------------------------------


class BatchQRView(LoginRequiredMixin, View):
    """GET /batches/<pk>/qr.png — returns a QR code PNG for the batch.

    The QR encodes the full URL to the batch detail page so any QR scanner
    (phone camera, dedicated app) opens the right page directly.
    Cached for 24 h — the URL never changes for a given batch.
    """

    login_url = LOGIN_URL

    def get(self, request, pk: int) -> HttpResponse:
        get_object_or_404(Batch, pk=pk)
        batch_url = request.build_absolute_uri(f"/batches/{pk}/")

        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_M,
            box_size=10,
            border=3,
        )
        qr.add_data(batch_url)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")

        buf = io.BytesIO()
        img.save(buf, format="PNG")

        return HttpResponse(
            buf.getvalue(),
            content_type="image/png",
            headers={"Cache-Control": "max-age=86400, immutable"},
        )


class BatchPrintView(LoginRequiredMixin, View):
    """GET /batches/<pk>/print/ — printable batch card with QR code.

    Opens in a new tab; the page auto-triggers window.print() so the user
    just taps Share → Print on mobile, or Ctrl+P on desktop.
    """

    login_url = LOGIN_URL

    def get(self, request, pk: int) -> HttpResponse:
        batch = get_object_or_404(
            Batch.objects.select_related("current_stage", "created_by"), pk=pk
        )
        return render(request, "pages/batch_print.html", {"batch": batch})


class BatchKartaView(LoginRequiredMixin, View):
    """GET /batches/<pk>/karta/ — zavod kartochkasiga o'xshash chop etish blanki."""

    login_url = LOGIN_URL

    def get(self, request, pk: int) -> HttpResponse:
        batch = get_object_or_404(
            Batch.objects.select_related("current_stage", "created_by"), pk=pk
        )
        return render(request, "pages/batch_karta.html", {"batch": batch})


class QRScannerView(LoginRequiredMixin, TemplateView):
    """Camera-based QR scanner. On successful scan redirects to batch detail."""

    template_name = "pages/qr_scanner.html"
    login_url = LOGIN_URL


# ---------------------------------------------------------------------------
# Foydalanuvchi so'rovlari — superadmin tasdiqlash sahifasi
# ---------------------------------------------------------------------------

def _send_telegram_message(telegram_id: int, text: str) -> None:
    """Telegram Bot API orqali foydalanuvchiga xabar yuborish (sinxron)."""
    import httpx
    from django.conf import settings as django_settings
    token = django_settings.TELEGRAM_BOT_TOKEN
    if not token or not telegram_id:
        return
    try:
        httpx.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": telegram_id, "text": text, "parse_mode": "HTML"},
            timeout=5,
        )
    except Exception:
        pass


class PendingUsersView(LoginRequiredMixin, View):
    """Tasdiqlash kutayotgan foydalanuvchilar ro'yxati — faqat admin."""
    login_url = LOGIN_URL

    def get(self, request):
        if not request.user.can_manage_web:
            return redirect("dashboard")
        from apps.accounts.models import User
        pending = User.objects.filter(
            is_approved=False,
            telegram_id__isnull=False,
        ).select_related("stage").order_by("date_joined")
        return render(request, "pages/pending_users.html", {"pending": pending})


class ApproveUserView(LoginRequiredMixin, View):
    """Foydalanuvchini tasdiqlash."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        if not request.user.can_manage_web:
            return redirect("dashboard")
        from apps.accounts.models import User
        user = get_object_or_404(User, pk=pk, is_approved=False, telegram_id__isnull=False)
        user.is_approved = True
        user.save(update_fields=["is_approved"])
        stage_name = user.stage.name if user.stage else "noma'lum"
        _send_telegram_message(
            user.telegram_id,
            f"✅ <b>Tabriklaymiz, {user.full_name}!</b>\n\n"
            f"Siz tizimga qabul qilindingiz.\n"
            f"🏭 Bo'lingiz: <b>{stage_name}</b>\n\n"
            f"Ishni boshlash uchun /start bosing.",
        )
        return redirect("pending_users")


class RejectUserView(LoginRequiredMixin, View):
    """Foydalanuvchi so'rovini rad etish."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        if not request.user.can_manage_web:
            return redirect("dashboard")
        from apps.accounts.models import User
        user = get_object_or_404(User, pk=pk, is_approved=False, telegram_id__isnull=False)
        telegram_id = user.telegram_id
        full_name = user.full_name
        user.delete()
        _send_telegram_message(
            telegram_id,
            f"❌ <b>{full_name}</b>, afsuski so'rovingiz rad etildi.\n\n"
            f"Muammo bo'lsa admin bilan bog'laning.",
        )
        return redirect("pending_users")


class UsersListView(LoginRequiredMixin, View):
    """Barcha tasdiqlangan operatorlar ro'yxati — bo'limlar bo'yicha."""
    login_url = LOGIN_URL

    def get(self, request):
        if not request.user.can_manage_web:
            return redirect("dashboard")
        from apps.accounts.models import User
        operators = (
            User.objects
            .filter(role=User.Role.OPERATOR)
            .select_related("stage")
            .order_by("stage__order", "stage__name", "full_name")
        )
        # Bo'limlar bo'yicha guruhlash
        from collections import defaultdict
        grouped: dict = defaultdict(list)
        no_stage: list = []
        for u in operators:
            if u.stage:
                grouped[u.stage].append(u)
            else:
                no_stage.append(u)
        return render(request, "pages/users_list.html", {
            "grouped": dict(grouped),
            "no_stage": no_stage,
            "total": operators.count(),
        })


class DeleteUserView(LoginRequiredMixin, View):
    """Foydalanuvchini o'chirish."""
    login_url = LOGIN_URL

    def post(self, request, pk: int):
        if not request.user.can_manage_web:
            return redirect("dashboard")
        from apps.accounts.models import User
        user = get_object_or_404(User, pk=pk, role=User.Role.OPERATOR)
        telegram_id = user.telegram_id
        full_name = user.full_name or user.username
        user.delete()
        if telegram_id:
            _send_telegram_message(
                telegram_id,
                f"⚠️ <b>{full_name}</b>, hisobingiz tizimdan o'chirildi.\n"
                f"Qayta ro'yxatdan o'tish uchun /start bosing.",
            )
        return redirect("users_list")


# ---------------------------------------------------------------------------
# Statistika dashboard
# ---------------------------------------------------------------------------

class StatsView(LoginRequiredMixin, View):
    """Superadmin uchun umumiy statistika + grafiklar."""
    login_url = LOGIN_URL

    def get(self, request):
        if not request.user.can_manage_web:
            return redirect("dashboard")

        import json
        import datetime
        from django.utils import timezone
        from django.db.models import Count, Sum
        from django.db.models.functions import TruncDate

        now = timezone.now()
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        thirty_days_ago = now - datetime.timedelta(days=29)

        TURI = [("ha", "Zakaz"), ("dop", "Dop"), ("namuna", "Namuna")]

        # Joriy oy: zakaz turi bo'yicha
        turi_rows = (
            Batch.objects
            .filter(created_at__gte=month_start)
            .values("zakaz_turi")
            .annotate(
                count=Count("id"),
                weight=Sum("weight_kg"),
                completed=Count("id", filter=Q(status=Batch.Status.COMPLETED)),
                rejected=Count("id", filter=Q(status=Batch.Status.REJECTED)),
            )
        )
        turi_map = {r["zakaz_turi"]: r for r in turi_rows}

        # Jami xulosa
        total = Batch.objects.filter(created_at__gte=month_start).aggregate(
            total=Count("id"),
            weight=Sum("weight_kg"),
            completed=Count("id", filter=Q(status=Batch.Status.COMPLETED)),
            rejected=Count("id", filter=Q(status=Batch.Status.REJECTED)),
            active=Count("id", filter=Q(status__in=[
                Batch.Status.IN_STAGE, Batch.Status.IN_TRANSIT, Batch.Status.PENDING
            ])),
        )

        # Kunlik yakunlangan (so'nggi 30 kun) — mark_completed → to_stage=None
        daily_qs = (
            BatchTransition.objects
            .filter(
                action=BatchTransition.Action.COMPLETE,
                to_stage__isnull=True,
                timestamp__gte=thirty_days_ago,
            )
            .annotate(date=TruncDate("timestamp"))
            .values("date")
            .annotate(count=Count("id"))
            .order_by("date")
        )
        daily_map = {str(r["date"]): r["count"] for r in daily_qs}
        day_labels, day_values = [], []
        for i in range(30):
            d = (thirty_days_ago + datetime.timedelta(days=i)).date()
            day_labels.append(d.strftime("%d-%b"))
            day_values.append(daily_map.get(str(d), 0))

        # Bo'lim o'tkazuvchanligi (joriy oy qabullari)
        stage_tp = list(
            BatchTransition.objects
            .filter(action=BatchTransition.Action.ACCEPT, timestamp__gte=month_start)
            .values("from_stage__name")
            .annotate(count=Count("id"))
            .order_by("-count")
        )

        # Chart: zakaz turi
        chart_turi = {
            "labels": [lbl for _, lbl in TURI],
            "counts": [turi_map.get(k, {}).get("count") or 0 for k, _ in TURI],
            "weights": [float(turi_map.get(k, {}).get("weight") or 0) for k, _ in TURI],
        }

        return render(request, "pages/stats.html", {
            "total": total,
            "turi_data": [(lbl, turi_map.get(k, {})) for k, lbl in TURI],
            "chart_turi":   json.dumps(chart_turi),
            "chart_labels": json.dumps(day_labels),
            "chart_values": json.dumps(day_values),
            "stage_tp":     stage_tp,
            "month_name":   now.strftime("%B %Y"),
        })


# ---------------------------------------------------------------------------
# Oylik hisobot
# ---------------------------------------------------------------------------

class HisobotView(LoginRequiredMixin, View):
    """Oylik va haftalik hisobot — zakaz turi bo'yicha alohida."""
    login_url = LOGIN_URL

    def get(self, request):
        if not request.user.can_manage_web:
            return redirect("dashboard")

        import datetime
        from django.utils import timezone
        from django.db.models import Count, Sum

        now = timezone.now()
        tz  = now.tzinfo
        mode = request.GET.get("mode", "oylik")
        if mode not in ("oylik", "haftalik"):
            mode = "oylik"

        TURI = [("ha", "Zakaz"), ("dop", "Dop"), ("namuna", "Namuna")]

        if mode == "haftalik":
            iso_now = now.isocalendar()
            try:
                year = int(request.GET.get("year", iso_now[0]))
                week = int(request.GET.get("week", iso_now[1]))
                if not (1 <= week <= 53):
                    raise ValueError
            except (ValueError, TypeError):
                year, week = iso_now[0], iso_now[1]

            start = datetime.datetime.fromisocalendar(year, week, 1).replace(
                hour=0, minute=0, second=0, microsecond=0, tzinfo=tz
            )
            end = start + datetime.timedelta(days=7)
            period_label = (
                f"{week}-hafta: {start.strftime('%d %b')} – "
                f"{(end - datetime.timedelta(days=1)).strftime('%d %b %Y')}"
            )

            weeks = []
            for i in range(16):
                d = now - datetime.timedelta(weeks=i)
                iso = d.isocalendar()
                ws = datetime.datetime.fromisocalendar(iso[0], iso[1], 1)
                we = ws + datetime.timedelta(days=6)
                weeks.append({
                    "year":  iso[0],
                    "week":  iso[1],
                    "label": f"{iso[1]}-hafta: {ws.strftime('%d %b')} – {we.strftime('%d %b %Y')}",
                })

            ctx_extra = {"mode": mode, "week": week, "weeks": weeks, "period_label": period_label}

        else:
            try:
                year  = int(request.GET.get("year",  now.year))
                month = int(request.GET.get("month", now.month))
                if not (1 <= month <= 12):
                    raise ValueError
            except (ValueError, TypeError):
                year, month = now.year, now.month

            start = datetime.datetime(year, month, 1, tzinfo=tz)
            end   = datetime.datetime(year + (month // 12), month % 12 + 1, 1, tzinfo=tz)
            period_label = start.strftime("%B %Y")

            months = []
            for i in range(13):
                d = now.replace(day=1) - datetime.timedelta(days=30 * i)
                months.append({"year": d.year, "month": d.month, "label": d.strftime("%B %Y")})

            ctx_extra = {"mode": mode, "year": year, "month": month, "months": months, "period_label": period_label}

        sections = []
        for code, label in TURI:
            qs = Batch.objects.filter(zakaz_turi=code, created_at__gte=start, created_at__lt=end)
            summary = qs.aggregate(
                total=Count("id"),
                weight=Sum("weight_kg"),
                completed=Count("id", filter=Q(status=Batch.Status.COMPLETED)),
                rejected=Count("id", filter=Q(status=Batch.Status.REJECTED)),
            )
            rows_qs = list(
                qs.values("customer")
                .annotate(
                    count=Count("id"),
                    weight=Sum("weight_kg"),
                    completed=Count("id", filter=Q(status=Batch.Status.COMPLETED)),
                    rejected=Count("id", filter=Q(status=Batch.Status.REJECTED)),
                )
                .order_by("-count")
            )
            for row in rows_qs:
                row["active"] = row["count"] - (row["completed"] or 0) - (row["rejected"] or 0)
            summary["active"] = (summary["total"] or 0) - (summary["completed"] or 0) - (summary["rejected"] or 0)
            sections.append({"code": code, "label": label, "summary": summary, "rows": rows_qs})

        return render(request, "pages/hisobot.html", {"sections": sections, **ctx_extra})

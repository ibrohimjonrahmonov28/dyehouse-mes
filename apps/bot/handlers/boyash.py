"""
BOYASH bo'limi handlerlari.

Menyu tugmalari:
  📥 Qabul qilish   → QR so'raydi → partiyani qabul qiladi
  🫕 Qozonga joylash → QR so'raydi → bo'sh qozonni tanlash
  📤 Jo'natish       → QR so'raydi → keyingi bo'limga jo'natadi

QR scan oqimi (boyash_qr_screen):
  IN_TRANSIT             → Qabul qilish
  IN_STAGE, qozonsiz     → Qozonga joylash
  IN_STAGE, qozonda      → Qozondan chiqarish + Jo'natish
  COMPLETED / REJECTED   → faqat ma'lumot

Ruxsat: stage.code == "BOYASH".
"""

import logging

from asgiref.sync import sync_to_async
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from apps.services.batch_service import BatchService
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError

from .base import get_user, get_batch, pk_from
from .notifications import notify_stage_arrival

logger = logging.getLogger(__name__)

STAGE_CODE = "BOYASH"
_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)


# ──────────────────────────────────────────────────────────
# Menyu tugmalari
# ──────────────────────────────────────────────────────────

async def handle_boyash_qabul(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📥 Qabul qilish — BOYASH da kutayotgan partiyalar ro'yxati."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat BOYASH operatorlari uchun.")
        return

    from apps.core.models import Batch
    batches = [
        b async for b in Batch.objects.filter(
            status=Batch.Status.IN_TRANSIT,
            current_stage=user.stage,
        ).order_by("created_at")[:20]
    ]

    if not batches:
        await update.message.reply_text(
            "📋 Ro'yxatda partiya yo'q.\n\n"
            "📷 Partiya QR kodini rasmga olib yuboring.",
        )
        return

    rows = []
    for b in batches:
        label = f"📦 {b.code}  |  {b.customer}  |  {b.color_code or '—'}"
        rows.append([InlineKeyboardButton(
            label,
            callback_data=f"boyash_accept:{b.pk}",
        )])

    await update.message.reply_text(
        f"📥 <b>Qabul kutayotganlar</b> ({len(batches)} ta)\n\n"
        f"Partiyani tanlang yoki QR kodini yuboring:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    await update.message.reply_text("📷 Ro'yxatda yo'q bo'lsa — QR kodini yuboring.")


async def handle_boyash_qozon(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """🫕 Qozonga joylash — navbatda kutayotgan partiyalar ro'yxati."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat BOYASH operatorlari uchun.")
        return

    from apps.core.models import Batch, QozonSession

    # Qozonga joylangan partiyalarning pk larini olish
    in_qozon_pks = set()
    async for s in QozonSession.objects.filter(qozon__isnull=False).values_list("batch_id", flat=True):
        in_qozon_pks.add(s)

    # IN_STAGE, BOYASH da, qozonda emas
    batches = [
        b async for b in Batch.objects.filter(
            status__in=[Batch.Status.IN_STAGE, Batch.Status.PENDING],
            current_stage=user.stage,
        ).order_by("created_at")[:20]
        if b.pk not in in_qozon_pks
    ]

    if not batches:
        await update.message.reply_text("✅ Qozon oldida kutayotgan partiya yo'q.")
        return

    rows = []
    for b in batches:
        label = f"📦 {b.code}  |  {b.customer}"
        rows.append([InlineKeyboardButton(
            label,
            callback_data=f"boyash_qozon_menu:{b.pk}",
        )])

    await update.message.reply_text(
        f"🫕 <b>Qozon kutayotganlar</b> ({len(batches)} ta)\n\nPartiyani tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def handle_boyash_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📤 Jo'natish bosildi."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat BOYASH operatorlari uchun.")
        return
    await update.message.reply_text("📷 Jo'natiladigan partiyaning QR kodini yuboring.")


# ──────────────────────────────────────────────────────────
# QR scan natijasi — BOYASH uchun
# ──────────────────────────────────────────────────────────

async def boyash_qr_screen(batch) -> tuple[str, InlineKeyboardMarkup | None]:
    """BOYASH operatori QR skanlaganda chiqadigan ekran."""
    from apps.core.models import Batch as B, QozonSession

    lines = [
        f"📦 <b>{batch.code}</b>",
        f"👤 {batch.customer}",
        f"⚖️ {batch.weight_kg} kg",
    ]
    buttons = []

    if batch.status == B.Status.IN_TRANSIT:
        lines.append("\n🚚 Qabul kutilmoqda")
        buttons.append([InlineKeyboardButton("✅ Qabul qilish", callback_data=f"boyash_accept:{batch.pk}")])

    elif batch.status in (B.Status.IN_STAGE, B.Status.PENDING):
        try:
            session = await QozonSession.objects.select_related("qozon").aget(batch=batch)
            if session.qozon:
                dur = session.vat_duration_minutes()
                lines.append(f"\n🫕 Qozon: <b>{session.qozon.name}</b>")
                lines.append(f"⏱ {dur} daqiqa")
                buttons.append([InlineKeyboardButton(
                    "✅ Tayyor — Qozondan chiqarish",
                    callback_data=f"boyash_done:{batch.pk}",
                )])
            else:
                dur = session.queue_duration_minutes()
                lines.append(f"\n🟡 Navbatda — {dur} daqiqa")
                buttons.append([InlineKeyboardButton(
                    "🫕 Qozonga joylashtirish",
                    callback_data=f"boyash_qozon_menu:{batch.pk}",
                )])
        except QozonSession.DoesNotExist:
            lines.append("\n🔵 Boyashda")
            buttons.append([InlineKeyboardButton(
                "🫕 Qozonga joylashtirish",
                callback_data=f"boyash_qozon_menu:{batch.pk}",
            )])
        buttons.append([InlineKeyboardButton("📤 Jo'natish", callback_data=f"boyash_send:{batch.pk}")])
        buttons.append([InlineKeyboardButton("❌ Brak", callback_data=f"reject_menu:{batch.pk}")])

    elif batch.status == B.Status.COMPLETED:
        lines.append("\n✅ Yakunlangan.")

    elif batch.status == B.Status.REJECTED:
        lines.append("\n❌ Brak qilingan.")

    text = "\n".join(lines)
    return text, InlineKeyboardMarkup(buttons) if buttons else None


# ──────────────────────────────────────────────────────────
# Qabul qilish
# ──────────────────────────────────────────────────────────

async def cb_boyash_accept(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_accept:{pk} — IN_TRANSIT → IN_STAGE + QozonSession yaratish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Faqat BOYASH operatorlari.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    try:
        await sync_to_async(BatchService.accept_at_stage)(batch, user)
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    # Qabul qilinganda QozonSession ochib qo'yamiz (navbatda kutadi)
    from apps.core.models import QozonSession
    await QozonSession.objects.aget_or_create(batch=batch)

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> qabul qilindi!\n"
        f"👤 {batch.customer} | ⚖️ {batch.weight_kg} kg\n\n"
        f"Qozonga joylashtirish uchun QR ni qaytadan skanlang.",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Qozon tanlash
# ──────────────────────────────────────────────────────────

async def cb_boyash_qozon_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_qozon_menu:{pk} — bo'sh qozonlar ro'yxati."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Qozon, QozonSession

    busy_ids = set()
    async for s in QozonSession.objects.filter(qozon__isnull=False).exclude(batch=batch):
        busy_ids.add(s.qozon_id)

    qozonlar = [q async for q in Qozon.objects.filter(is_active=True).order_by("name")]

    if not qozonlar:
        await query.answer("Hech qanday qozon topilmadi.", show_alert=True)
        return

    buttons = []
    for q in qozonlar:
        if q.pk in busy_ids:
            buttons.append([InlineKeyboardButton(
                f"🔴 {q.name} ({q.capacity_kg} kg) — Band",
                callback_data=f"boyash_busy:{q.pk}",
            )])
        else:
            buttons.append([InlineKeyboardButton(
                f"🟢 {q.name} ({q.capacity_kg} kg) — Bo'sh",
                callback_data=f"boyash_qozon_ask:{batch.pk}:{q.pk}",
            )])
    buttons.append([InlineKeyboardButton("❌ Bekor", callback_data=f"boyash_cancel:{batch.pk}")])

    await query.edit_message_text(
        f"🫕 <b>{batch.code}</b> — qozon tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cb_boyash_busy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_busy:{qozon_pk} — band qozonga bosish."""
    query = update.callback_query
    await query.answer("Bu qozon band! Bo'sh qozonni tanlang. 🔴", show_alert=True)


async def cb_boyash_qozon_ask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_qozon_ask:{batch_pk}:{qozon_pk} — tasdiqlash ekrani."""
    query = update.callback_query
    await query.answer()

    parts = query.data.split(":")
    batch = await get_batch(int(parts[1]))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Qozon
    try:
        qozon = await Qozon.objects.aget(pk=int(parts[2]), is_active=True)
    except Qozon.DoesNotExist:
        await query.answer("Qozon topilmadi.", show_alert=True)
        return

    await query.edit_message_text(
        f"🫕 <b>Qozonga joylashni tasdiqlang</b>\n\n"
        f"📦 Partiya: <b>{batch.code}</b>\n"
        f"👤 Mijoz: {batch.customer}\n"
        f"⚖️ Og'irlik: {batch.weight_kg} kg\n\n"
        f"🟢 Qozon: <b>{qozon.name}</b> ({qozon.capacity_kg} kg)",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"boyash_qozon_set:{batch.pk}:{qozon.pk}"),
            InlineKeyboardButton("🔙 Ortga", callback_data=f"boyash_qozon_menu:{batch.pk}"),
        ]]),
    )


async def cb_boyash_qozon_set(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_qozon_set:{batch_pk}:{qozon_pk} — qozonga joylashtirish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    parts = query.data.split(":")
    batch = await get_batch(int(parts[1]))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Qozon, QozonSession
    from django.utils import timezone

    try:
        qozon = await Qozon.objects.aget(pk=int(parts[2]), is_active=True)
    except Qozon.DoesNotExist:
        await query.answer("Qozon topilmadi.", show_alert=True)
        return

    is_busy = await QozonSession.objects.filter(qozon=qozon).exclude(batch=batch).aexists()
    if is_busy:
        await query.answer(f"{qozon.name} hozir band! Boshqa qozon tanlang.", show_alert=True)
        return

    try:
        session = await QozonSession.objects.aget(batch=batch)
    except QozonSession.DoesNotExist:
        session = await QozonSession.objects.acreate(batch=batch)

    session.qozon = qozon
    session.vat_since = timezone.now()
    await session.asave(update_fields=["qozon", "vat_since"])

    await query.edit_message_text(
        f"🫕 <b>{batch.code}</b> → <b>{qozon.name}</b> ga joylashtirildi!\n"
        f"⏱ Jarayon boshlandi.",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Qozondan chiqarish
# ──────────────────────────────────────────────────────────

async def cb_boyash_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_done:{pk} — qozondan chiqarish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import QozonSession

    try:
        session = await QozonSession.objects.select_related("qozon").aget(batch=batch)
        qozon_name = session.qozon.name if session.qozon else "Qozon"
        dur = session.vat_duration_minutes()
        await session.adelete()
    except QozonSession.DoesNotExist:
        qozon_name = "Qozon"
        dur = 0

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> qozondan chiqarildi!\n"
        f"🫕 {qozon_name} — {dur} daqiqa\n\n"
        f"Jo'natish uchun QR ni qaytadan skanlang.",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Jo'natish oqimi
# ──────────────────────────────────────────────────────────

async def cb_boyash_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_send:{pk} — bo'lim tanlash (3 ustun)."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    # Qozonda bo'lsa — avtomatik chiqaramiz (foydalanuvchiga ko'rsatmasdan)
    from apps.core.models import QozonSession, Stage
    try:
        session = await QozonSession.objects.aget(batch=batch)
        await session.adelete()
    except QozonSession.DoesNotExist:
        pass

    stages = [
        s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")
        if s.code != STAGE_CODE
    ]

    if not stages:
        await query.answer("Jo'natish uchun bo'lim topilmadi.", show_alert=True)
        return

    all_btns = [
        InlineKeyboardButton(s.name, callback_data=f"boyash_send_to:{batch.pk}:{s.pk}")
        for s in stages
    ]
    rows = [all_btns[i:i + 3] for i in range(0, len(all_btns), 3)]
    rows.append([InlineKeyboardButton("❌ Bekor", callback_data=f"boyash_cancel:{batch.pk}")])

    await query.edit_message_text(
        f"📤 <b>{batch.code}</b> — qayerga jo'natish?\n\nBo'limni tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def cb_boyash_send_to(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_send_to:{batch_pk}:{stage_pk} — tasdiqlash ekrani."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    parts = query.data.split(":")
    batch = await get_batch(int(parts[1]))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Stage
    try:
        stage = await Stage.objects.aget(pk=int(parts[2]), is_active=True)
    except Stage.DoesNotExist:
        await query.answer("Bo'lim topilmadi.", show_alert=True)
        return

    text = (
        f"📤 <b>Jo'natishni tasdiqlang</b>\n\n"
        f"📦 Partiya: <b>{batch.code}</b>\n"
        f"👤 Mijoz: {batch.customer}\n"
        f"🧵 Artikul: {batch.artikul or '—'}\n"
        f"⚖️ Og'irlik: {batch.weight_kg} kg\n"
        f"🔢 Rulon: {batch.rolik_soni} ta\n\n"
        f"➡️ <b>{stage.name}</b> ga jo'natiladi"
    )

    await query.edit_message_text(
        text,
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"boyash_confirm:{batch.pk}:{stage.pk}"),
                InlineKeyboardButton("🔙 Ortga", callback_data=f"boyash_send:{batch.pk}"),
            ]
        ]),
    )


async def cb_boyash_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_confirm:{batch_pk}:{stage_pk} — haqiqiy jo'natish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    parts = query.data.split(":")
    batch = await get_batch(int(parts[1]))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Stage
    try:
        stage = await Stage.objects.aget(pk=int(parts[2]), is_active=True)
    except Stage.DoesNotExist:
        await query.answer("Bo'lim topilmadi.", show_alert=True)
        return

    try:
        await sync_to_async(BatchService.send_to_stage)(batch, stage, user)
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    await notify_stage_arrival(context.bot, batch, stage)

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> → <b>{stage.name}</b> ga jo'natildi!\n\n"
        f"👤 {batch.customer}  |  ⚖️ {batch.weight_kg} kg",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Bekor qilish
# ──────────────────────────────────────────────────────────

async def cb_boyash_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """boyash_cancel:{pk}"""
    query = update.callback_query
    await query.answer("Bekor qilindi.")
    await query.edit_message_reply_markup(reply_markup=None)

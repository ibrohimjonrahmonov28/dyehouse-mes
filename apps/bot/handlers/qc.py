"""
QC (Sifat nazorati) bo'limi handlerlari.

Menyu:
  📥 Qabul qilish → kutayotgan partiyalar ro'yxati
  📤 Jo'natish    → balansidagi partiyalar → OK / Tamir / Brak

Ruxsat: stage.code == "QC".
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

STAGE_CODE = "QC"
_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)


# ──────────────────────────────────────────────────────────
# Menyu: Qabul qilish
# ──────────────────────────────────────────────────────────

async def handle_qc_qabul(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📥 Qabul qilish — QC da kutayotgan partiyalar ro'yxati."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat QC operatorlari uchun.")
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
            "✅ Hozircha qabul kutayotgan partiya yo'q.\n\n"
            "📷 Partiya QR kodini rasmga olib yuboring.",
        )
        return

    rows = [
        [InlineKeyboardButton(
            f"📦 {b.code}  |  {b.customer}  |  {b.color_code or '—'}",
            callback_data=f"qc_accept:{b.pk}",
        )]
        for b in batches
    ]

    await update.message.reply_text(
        f"📥 <b>Qabul kutayotganlar</b> ({len(batches)} ta)\n\nPartiyani tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    await update.message.reply_text("📷 Ro'yxatda yo'q bo'lsa — QR kodini yuboring.")


# ──────────────────────────────────────────────────────────
# Menyu: Jo'natish (balans ro'yxati)
# ──────────────────────────────────────────────────────────

async def handle_qc_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📤 Jo'natish — QC balansidagi partiyalar ro'yxati."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat QC operatorlari uchun.")
        return

    from apps.core.models import Batch
    batches = [
        b async for b in Batch.objects.filter(
            status__in=[Batch.Status.IN_STAGE, Batch.Status.PENDING],
            current_stage=user.stage,
        ).order_by("created_at")[:20]
    ]

    if not batches:
        await update.message.reply_text("✅ Balansda partiya yo'q.")
        return

    rows = [
        [InlineKeyboardButton(
            f"📦 {b.code}  |  {b.customer}  |  {b.color_code or '—'}",
            callback_data=f"qc_result:{b.pk}",
        )]
        for b in batches
    ]

    await update.message.reply_text(
        f"🔍 <b>QC balansidagi partiyalar</b> ({len(batches)} ta)\n\nPartiyani tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


# ──────────────────────────────────────────────────────────
# QR scan natijasi — QC uchun
# ──────────────────────────────────────────────────────────

async def qc_qr_screen(batch) -> tuple[str, InlineKeyboardMarkup | None]:
    """QC operatori QR skanlaganda chiqadigan ekran."""
    from apps.core.models import Batch as B

    lines = [
        f"📦 <b>{batch.code}</b>",
        f"👤 {batch.customer}",
        f"⚖️ {batch.weight_kg} kg",
    ]
    buttons = []

    if batch.status == B.Status.IN_TRANSIT:
        lines.append("\n🚚 Qabul kutilmoqda")
        buttons.append([InlineKeyboardButton("✅ Qabul qilish", callback_data=f"qc_accept:{batch.pk}")])

    elif batch.status in (B.Status.IN_STAGE, B.Status.PENDING):
        lines.append("\n🔍 QC tekshiruvida")
        buttons = [
            [InlineKeyboardButton("✅ OK", callback_data=f"qc_ok:{batch.pk}")],
            [InlineKeyboardButton("🔧 Tamir", callback_data=f"qc_tamir:{batch.pk}")],
            [InlineKeyboardButton("❌ Brak", callback_data=f"qc_brak:{batch.pk}")],
        ]

    elif batch.status == B.Status.COMPLETED:
        lines.append("\n✅ Yakunlangan.")
    elif batch.status == B.Status.REJECTED:
        lines.append("\n❌ Brak qilingan.")

    text = "\n".join(lines)
    return text, InlineKeyboardMarkup(buttons) if buttons else None


# ──────────────────────────────────────────────────────────
# Qabul qilish
# ──────────────────────────────────────────────────────────

async def cb_qc_accept(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_accept:{pk}"""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Faqat QC operatorlari.", show_alert=True)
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

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> QC ga qabul qilindi!\n"
        f"👤 {batch.customer}  |  ⚖️ {batch.weight_kg} kg",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Natija tanlash (ro'yxatdan)
# ──────────────────────────────────────────────────────────

async def cb_qc_result(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_result:{pk} — partiya tanlanganda 3 ta natija tugmasi."""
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

    await query.edit_message_text(
        f"🔍 <b>{batch.code}</b> — QC natijasi\n\n"
        f"👤 {batch.customer}\n"
        f"🧵 {batch.artikul or '—'}\n"
        f"⚖️ {batch.weight_kg} kg  |  🔢 {batch.rolik_soni} ta\n\n"
        f"Natijani tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ OK", callback_data=f"qc_ok:{batch.pk}")],
            [InlineKeyboardButton("🔧 Tamir", callback_data=f"qc_tamir:{batch.pk}")],
            [InlineKeyboardButton("❌ Brak", callback_data=f"qc_brak:{batch.pk}")],
        ]),
    )


# ──────────────────────────────────────────────────────────
# OK → Upakovka
# ──────────────────────────────────────────────────────────

async def cb_qc_ok(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_ok:{pk} — QC OK, Upakovkaga jo'natish."""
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

    from apps.core.models import Stage
    try:
        upakovka = await Stage.objects.aget(code="UPAKOVKA", is_active=True)
    except Stage.DoesNotExist:
        await query.answer("Upakovka bo'limi topilmadi.", show_alert=True)
        return

    try:
        await sync_to_async(BatchService.send_to_stage)(batch, upakovka, user)
        await sync_to_async(BatchService.accept_at_stage)(batch, user)
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    await notify_stage_arrival(context.bot, batch, upakovka)

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> QC dan o'tdi!\n"
        f"📦 <b>{upakovka.name}</b> balansiga avtomatik tushdi.",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Tamir → bo'lim tanlash
# ──────────────────────────────────────────────────────────

async def cb_qc_tamir(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_tamir:{pk} — tamir uchun bo'lim tanlash (3 ustun)."""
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

    from apps.core.models import Stage
    stages = [
        s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")
        if s.code not in (STAGE_CODE, "UPAKOVKA")
    ]

    all_btns = [
        InlineKeyboardButton(s.name, callback_data=f"qc_tamir_to:{batch.pk}:{s.pk}")
        for s in stages
    ]
    rows = [all_btns[i:i + 3] for i in range(0, len(all_btns), 3)]
    rows.append([InlineKeyboardButton("🔙 Ortga", callback_data=f"qc_result:{batch.pk}")])

    await query.edit_message_text(
        f"🔧 <b>{batch.code}</b> — qaysi bo'limga tamir uchun?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def cb_qc_tamir_to(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_tamir_to:{batch_pk}:{stage_pk} — tasdiqlash."""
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

    await query.edit_message_text(
        f"🔧 <b>Tamirga jo'natishni tasdiqlang</b>\n\n"
        f"📦 {batch.code}  |  👤 {batch.customer}\n"
        f"⚖️ {batch.weight_kg} kg\n\n"
        f"➡️ <b>{stage.name}</b> ga jo'natiladi",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"qc_tamir_confirm:{batch.pk}:{stage.pk}"),
            InlineKeyboardButton("🔙 Ortga", callback_data=f"qc_tamir:{batch.pk}"),
        ]]),
    )


async def cb_qc_tamir_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_tamir_confirm:{batch_pk}:{stage_pk} — jo'natish."""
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
        await sync_to_async(BatchService.send_to_stage)(batch, stage, user, notes="QC: Tamir uchun qaytarildi")
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    await notify_stage_arrival(context.bot, batch, stage)

    await query.edit_message_text(
        f"🔧 <b>{batch.code}</b> tamir uchun → <b>{stage.name}</b> ga jo'natildi.",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Brak
# ──────────────────────────────────────────────────────────

async def cb_qc_brak(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_brak:{pk} — tasdiqlash ekrani."""
    query = update.callback_query
    await query.answer()

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    await query.edit_message_text(
        f"❌ <b>{batch.code}</b> ni brak qilmoqchimisiz?\n\n"
        f"Bu amalni qaytarib bo'lmaydi!",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Ha, brak", callback_data=f"qc_brak_confirm:{batch.pk}"),
            InlineKeyboardButton("🔙 Ortga", callback_data=f"qc_result:{batch.pk}"),
        ]]),
    )


async def cb_qc_brak_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_brak_confirm:{pk} — brak qilish."""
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

    try:
        await sync_to_async(BatchService.reject)(batch, user)
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    await query.edit_message_text(
        f"❌ <b>{batch.code}</b> brak qilindi.",
        parse_mode="HTML",
    )

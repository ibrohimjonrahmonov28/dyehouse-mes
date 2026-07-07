"""
UPAKOVKA bo'limi handlerlari.

Oqim:
  QC dan OK o'tgan partiyalar avtomatik UPAKOVKA balansiga tushadi.
  Operator faqat 📤 Jo'natish tugmasini bosadi:
    → balansidagi partiyalar ro'yxati
    → partiya tanlaydi
    → "📦 Skladga jo'natish" tasdiqlash
    → BatchService.mark_completed → status = COMPLETED

Ruxsat: stage.code == "UPAKOVKA".
"""

import logging

from asgiref.sync import sync_to_async
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from apps.services.batch_service import BatchService
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError

from .base import get_user, get_batch, pk_from

logger = logging.getLogger(__name__)

STAGE_CODE = "UPAKOVKA"
_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)


# ──────────────────────────────────────────────────────────
# Menyu: Jo'natish (balans ro'yxati)
# ──────────────────────────────────────────────────────────

async def handle_upakovka_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📤 Jo'natish — UPAKOVKA balansidagi partiyalar ro'yxati."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat UPAKOVKA operatorlari uchun.")
        return

    from apps.core.models import Batch
    batches = [
        b async for b in Batch.objects.filter(
            status__in=[Batch.Status.IN_STAGE, Batch.Status.PENDING],
            current_stage=user.stage,
        ).order_by("created_at")[:20]
    ]

    if not batches:
        await update.message.reply_text(
            "✅ Balansda partiya yo'q.\n\n"
            "📷 Partiya QR kodini rasmga olib yuboring.",
        )
        return

    rows = [
        [InlineKeyboardButton(
            f"📦 {b.code}  |  {b.customer}  |  {b.color_code or '—'}",
            callback_data=f"upakovka_send:{b.pk}",
        )]
        for b in batches
    ]

    await update.message.reply_text(
        f"📦 <b>Upakovka — tayyor partiyalar</b> ({len(batches)} ta)\n\nPartiyani tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


# ──────────────────────────────────────────────────────────
# QR scan natijasi — UPAKOVKA uchun
# ──────────────────────────────────────────────────────────

async def upakovka_qr_screen(batch) -> tuple[str, InlineKeyboardMarkup | None]:
    """UPAKOVKA operatori QR skanlaganda chiqadigan ekran."""
    from apps.core.models import Batch as B

    lines = [
        f"📦 <b>{batch.code}</b>",
        f"👤 {batch.customer}",
        f"🧵 {batch.artikul or '—'}",
        f"⚖️ {batch.weight_kg} kg  |  🔢 {batch.rolik_soni} ta",
    ]
    buttons = []

    if batch.status in (B.Status.IN_STAGE, B.Status.PENDING):
        lines.append("\n📦 Upakovka tayyor")
        buttons.append([InlineKeyboardButton(
            "🏪 Skladga jo'natish", callback_data=f"upakovka_send:{batch.pk}"
        )])

    elif batch.status == B.Status.IN_TRANSIT:
        lines.append("\n🚚 Qabul kutilmoqda (avtomatik keladi)")

    elif batch.status == B.Status.COMPLETED:
        lines.append("\n✅ Yakunlangan — Skladda.")

    elif batch.status == B.Status.REJECTED:
        lines.append("\n❌ Brak qilingan.")

    text = "\n".join(lines)
    return text, InlineKeyboardMarkup(buttons) if buttons else None


# ──────────────────────────────────────────────────────────
# Jo'natish → tasdiqlash
# ──────────────────────────────────────────────────────────

async def cb_upakovka_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """upakovka_send:{pk} — tasdiqlash ekrani."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Faqat UPAKOVKA operatorlari.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    await query.edit_message_text(
        f"🏪 <b>Skladga jo'natishni tasdiqlang</b>\n\n"
        f"📦 Partiya: <b>{batch.code}</b>\n"
        f"👤 Mijoz: {batch.customer}\n"
        f"🧵 Artikul: {batch.artikul or '—'}\n"
        f"⚖️ Og'irlik: {batch.weight_kg} kg\n"
        f"🔢 Rulon: {batch.rolik_soni} ta\n\n"
        f"Bu partiya yakunlanadi va Skladdagi hisobda qoladi.",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"upakovka_confirm:{batch.pk}"),
            InlineKeyboardButton("❌ Bekor", callback_data=f"upakovka_cancel:{batch.pk}"),
        ]]),
    )


async def cb_upakovka_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """upakovka_confirm:{pk} — partiyani yakunlash (mark_completed)."""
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
        await sync_to_async(BatchService.mark_completed)(batch, user)
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> muvaffaqiyatli yakunlandi!\n\n"
        f"👤 {batch.customer}  |  ⚖️ {batch.weight_kg} kg\n"
        f"🏪 Skladga topshirildi.",
        parse_mode="HTML",
    )


async def cb_upakovka_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """upakovka_cancel:{pk} — bekor qilish."""
    query = update.callback_query
    await query.answer("Bekor qilindi.")
    await query.edit_message_reply_markup(reply_markup=None)

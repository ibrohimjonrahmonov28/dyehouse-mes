"""
OCHMA bo'limi handlerlari.

Oqim:
  QR scan → partiya ma'lumoti + [Jo'natish]
  → Bo'lim tanlash (3 ustun)
  → Tasdiqlash (to'liq ma'lumot)
  → Jo'natish → IN_TRANSIT → destination operatorlariga push

Ruxsat: stage.code == "OCHMA" bo'lgan tasdiqlangan operatorlar.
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

STAGE_CODE = "OCHMA"
_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)


# ──────────────────────────────────────────────────────────
# Menyu: "📤 Jo'natish" tugmasi bosilganda
# ──────────────────────────────────────────────────────────

async def handle_ochma_send_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Foydalanuvchi '📤 Jo'natish' tugmasini bosdi — QR so'raymiz."""
    user = await get_user(update.effective_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await update.message.reply_text("⛔ Faqat OCHMA operatorlari uchun.")
        return
    await update.message.reply_text(
        "📷 Partiya QR kodini rasmga olib yuboring.",
    )


# ──────────────────────────────────────────────────────────
# QR scan natijasi — OCHMA uchun
# ──────────────────────────────────────────────────────────

async def ochma_qr_screen(batch) -> tuple[str, InlineKeyboardMarkup | None]:
    """
    OCHMA operatori QR skanlaganda chiqadigan ekran.
    Faqat kod, mijoz va kg ko'rsatiladi.
    """
    from apps.core.models import Batch as B

    lines = [
        f"📦 <b>{batch.code}</b>",
        f"👤 {batch.customer}",
        f"⚖️ {batch.weight_kg} kg",
    ]
    text = "\n".join(lines)

    if batch.status == B.Status.IN_TRANSIT:
        # Hali qabul qilinmagan (boshqa bo'limdan kelgan yoki yangi)
        buttons = [[InlineKeyboardButton("✅ Qabul qilish", callback_data=f"ochma_accept:{batch.pk}")]]

    elif batch.status in (B.Status.IN_STAGE, B.Status.PENDING):
        buttons = [[InlineKeyboardButton("📤 Jo'natish", callback_data=f"ochma_send:{batch.pk}")]]

    elif batch.status == B.Status.COMPLETED:
        text += "\n\n✅ Bu partiya yakunlangan."
        buttons = []

    elif batch.status == B.Status.REJECTED:
        text += "\n\n❌ Bu partiya brak qilingan."
        buttons = []

    else:
        buttons = []

    return text, InlineKeyboardMarkup(buttons) if buttons else None


# ──────────────────────────────────────────────────────────
# OCHMA — qabul qilish (agar IN_TRANSIT bo'lsa)
# ──────────────────────────────────────────────────────────

async def cb_ochma_accept(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ochma_accept:{pk}"""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Faqat OCHMA operatorlari qabul qila oladi.", show_alert=True)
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
        f"✅ <b>{batch.code}</b> qabul qilindi!\n"
        f"👤 {batch.customer}\n"
        f"⚖️ {batch.weight_kg} kg\n\n"
        f"Jo'natish uchun QR ni qaytadan skanlang.",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# OCHMA — bo'lim tanlash (3 ustun)
# ──────────────────────────────────────────────────────────

async def cb_ochma_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ochma_send:{pk} — jo'natish uchun bo'lim tanlash."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user or not user.stage or user.stage.code != STAGE_CODE:
        await query.answer("⛔ Faqat OCHMA operatorlari jo'nata oladi.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Stage
    stages = [
        s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")
        if s.code != STAGE_CODE
    ]

    if not stages:
        await query.answer("Jo'natish uchun bo'lim topilmadi.", show_alert=True)
        return

    # 3 ta ustun qilib joylashtirish
    all_btns = [
        InlineKeyboardButton(s.name, callback_data=f"ochma_send_to:{batch.pk}:{s.pk}")
        for s in stages
    ]
    rows = [all_btns[i:i + 3] for i in range(0, len(all_btns), 3)]
    rows.append([InlineKeyboardButton("❌ Bekor", callback_data=f"ochma_cancel:{batch.pk}")])

    await query.edit_message_text(
        f"📤 <b>{batch.code}</b> — qayerga jo'natish?\n\nBo'limni tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(rows),
    )


# ──────────────────────────────────────────────────────────
# OCHMA — tasdiqlash ekrani
# ──────────────────────────────────────────────────────────

async def cb_ochma_send_to(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ochma_send_to:{batch_pk}:{stage_pk} — to'liq ma'lumot + tasdiqlash."""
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
                InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"ochma_confirm:{batch.pk}:{stage.pk}"),
                InlineKeyboardButton("🔙 Ortga", callback_data=f"ochma_send:{batch.pk}"),
            ]
        ]),
    )


# ──────────────────────────────────────────────────────────
# OCHMA — haqiqiy jo'natish
# ──────────────────────────────────────────────────────────

async def cb_ochma_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ochma_confirm:{batch_pk}:{stage_pk} — batch jo'natish."""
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

    # Destination bo'limdagi operatorlarga push xabar
    await notify_stage_arrival(context.bot, batch, stage)

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> → <b>{stage.name}</b> ga jo'natildi!\n\n"
        f"👤 {batch.customer}  |  ⚖️ {batch.weight_kg} kg",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────────────────
# Bekor qilish
# ──────────────────────────────────────────────────────────

async def cb_ochma_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """ochma_cancel:{pk}"""
    query = update.callback_query
    await query.answer("Bekor qilindi.")
    await query.edit_message_reply_markup(reply_markup=None)

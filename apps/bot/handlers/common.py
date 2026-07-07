"""
Barcha bo'limlarga umumiy callback handlerlari:
  info, accept, done, send (menu/to/confirm/back/cancel), reject.

Har bir handler ichida user.stage tekshiriladi —
tegishli bo'lim operatori ekanligini `ochma.py`, `boyash.py` va
boshqalar o'zlari qo'shimcha tekshiradi.
"""

import logging

from asgiref.sync import sync_to_async
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from apps.services.batch_service import BatchService
from apps.services.exceptions import BatchAlreadyProcessedError, BatchTransitionError

from .base import get_user, get_batch, batch_info, pk_from
from .notifications import notify_stage_arrival

logger = logging.getLogger(__name__)

_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)


# ──────────────────────────────────────────────
# INFO
# ──────────────────────────────────────────────

async def cb_info(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """info:{pk} — partiya ma'lumotlarini ko'rsatish."""
    query = update.callback_query
    await query.answer()
    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return
    await query.message.reply_text(batch_info(batch), parse_mode="HTML")


# ──────────────────────────────────────────────
# ACCEPT
# ──────────────────────────────────────────────

async def cb_accept(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """accept:{pk} — IN_TRANSIT → IN_STAGE."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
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

    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text(
        f"✅ <b>{batch.code}</b> qabul qilindi!\n"
        f"🏭 {batch.current_stage.name}",
        parse_mode="HTML",
    )


# ──────────────────────────────────────────────
# DONE (bosqichni yakunlash → avtomatik QC ga)
# ──────────────────────────────────────────────

async def cb_done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """done:{pk} — IN_STAGE → PENDING → auto QC ga jo'natish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user:
        await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
        return

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    try:
        await sync_to_async(BatchService.complete_at_stage)(batch, user)
    except _ERRORS as exc:
        await query.answer(str(exc)[:200], show_alert=True)
        return

    # Avtomatik QC ga jo'natish
    qc_stage = None
    try:
        from apps.core.models import Stage
        qc_stage = await Stage.objects.aget(code="QC", is_active=True)
        await sync_to_async(BatchService.send_to_stage)(
            batch, qc_stage, user, notes="Avtomatik — QC ga jo'natildi"
        )
        await notify_stage_arrival(context.bot, batch, qc_stage)
    except Exception:
        pass

    await query.edit_message_reply_markup(reply_markup=None)
    text = (
        f"✅ <b>{batch.code}</b> bajarildi!\n➡️ {qc_stage.name} ga jo'natildi"
        if qc_stage else
        f"✅ <b>{batch.code}</b> bajarildi!"
    )
    await query.message.reply_text(text, parse_mode="HTML")


# ──────────────────────────────────────────────
# SEND FLOW
# ──────────────────────────────────────────────

async def cb_send_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """send_menu:{pk} — jo'natish uchun bo'lim tanlash."""
    query = update.callback_query
    await query.answer()

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Stage
    stages = [
        s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")
        if s.pk != batch.current_stage_id
    ]

    buttons = [
        [InlineKeyboardButton(f"🏭 {s.name}", callback_data=f"send_to:{batch.pk}:{s.pk}")]
        for s in stages
    ]
    buttons.append([InlineKeyboardButton("❌ Bekor", callback_data=f"cancel_send:{batch.pk}")])

    await query.message.reply_text(
        f"📤 <b>{batch.code}</b> — qayerga jo'natish?\n\nBo'limni tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cb_send_to(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """send_to:{batch_pk}:{stage_pk} — tasdiqlash ekrani."""
    query = update.callback_query
    await query.answer()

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

    from_name = batch.current_stage.name if batch.current_stage else "?"
    await query.edit_message_text(
        f"📤 <b>{batch.code}</b>\n\n"
        f"<b>{from_name}</b> → <b>{stage.name}</b>\n\n"
        f"Jo'natishni tasdiqlaysizmi?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Ha", callback_data=f"send_confirm:{batch.pk}:{stage.pk}"),
            InlineKeyboardButton("🔙 Ortga", callback_data=f"send_back:{batch.pk}"),
        ]]),
    )


async def cb_send_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """send_confirm:{batch_pk}:{stage_pk} — haqiqiy jo'natish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user:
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

    # Xabarnoma — bo'limdagi operatorlarga
    await notify_stage_arrival(context.bot, batch, stage)

    await query.edit_message_text(
        f"✅ <b>{batch.code}</b> → <b>{stage.name}</b> ga jo'natildi!",
        parse_mode="HTML",
    )


async def cb_send_back(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """send_back:{pk} — bo'lim tanlashga qaytish."""
    query = update.callback_query
    await query.answer()

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    from apps.core.models import Stage
    stages = [
        s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")
        if s.pk != batch.current_stage_id
    ]

    buttons = [
        [InlineKeyboardButton(f"🏭 {s.name}", callback_data=f"send_to:{batch.pk}:{s.pk}")]
        for s in stages
    ]
    buttons.append([InlineKeyboardButton("❌ Bekor", callback_data=f"cancel_send:{batch.pk}")])

    await query.edit_message_text(
        f"📤 <b>{batch.code}</b> — qayerga jo'natish?\n\nBo'limni tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def cb_cancel_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """cancel_send:{pk} — bekor qilish."""
    query = update.callback_query
    await query.answer("Bekor qilindi.")
    await query.edit_message_reply_markup(reply_markup=None)


# ──────────────────────────────────────────────
# REJECT (BRAK)
# ──────────────────────────────────────────────

async def cb_reject_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """reject_menu:{pk} — brak tasdiqlash ekrani."""
    query = update.callback_query
    await query.answer()

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    await query.message.reply_text(
        f"❌ <b>{batch.code}</b> ni brak qilmoqchimisiz?\n\n"
        f"Bu amalni qaytarib bo'lmaydi!",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Ha, brak", callback_data=f"reject_confirm:{batch.pk}"),
            InlineKeyboardButton("🔙 Yo'q", callback_data=f"cancel_send:{batch.pk}"),
        ]]),
    )


async def cb_reject_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """reject_confirm:{pk} — partiyani brak qilish."""
    query = update.callback_query
    await query.answer()

    user = await get_user(query.from_user.id)
    if not user:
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

    await query.edit_message_reply_markup(reply_markup=None)
    await query.message.reply_text(
        f"❌ <b>{batch.code}</b> brak qilindi.\n🏭 {batch.current_stage.name if batch.current_stage else ''}",
        parse_mode="HTML",
    )

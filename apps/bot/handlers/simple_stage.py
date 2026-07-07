"""
RAM, PECHAT, SANFOR kabi bir xil oqimga ega oddiy bo'limlar uchun
handler factory. Har bir bo'lim uchun alohida fayl o'rniga ishlatiladi.

Oqim: qabul qilish → QR scan → jo'natish (bo'lim tanlash → tasdiqlash)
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

_ERRORS = (BatchTransitionError, BatchAlreadyProcessedError)

# stage_code → handlers dict
_registry: dict[str, dict] = {}


def _build(stage_code: str, prefix: str) -> dict:
    """Berilgan stage_code uchun barcha handlerlarni yaratadi."""

    async def handle_qabul(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = await get_user(update.effective_user.id)
        if not user or not user.stage or user.stage.code != stage_code:
            await update.message.reply_text(f"⛔ Faqat {stage_code} operatorlari uchun.")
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
                callback_data=f"{prefix}_accept:{b.pk}",
            )]
            for b in batches
        ]
        await update.message.reply_text(
            f"📥 <b>Qabul kutayotganlar</b> ({len(batches)} ta)\n\nPartiyani tanlang:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        await update.message.reply_text("📷 Ro'yxatda yo'q bo'lsa — QR kodini yuboring.")

    async def handle_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = await get_user(update.effective_user.id)
        if not user or not user.stage or user.stage.code != stage_code:
            await update.message.reply_text(f"⛔ Faqat {stage_code} operatorlari uchun.")
            return
        await update.message.reply_text("📷 Jo'natiladigan partiyaning QR kodini yuboring.")

    async def qr_screen(batch) -> tuple[str, InlineKeyboardMarkup | None]:
        from apps.core.models import Batch as B
        lines = [
            f"📦 <b>{batch.code}</b>",
            f"👤 {batch.customer}",
            f"⚖️ {batch.weight_kg} kg",
        ]
        buttons = []

        if batch.status == B.Status.IN_TRANSIT:
            lines.append("\n🚚 Qabul kutilmoqda")
            buttons.append([InlineKeyboardButton(
                "✅ Qabul qilish", callback_data=f"{prefix}_accept:{batch.pk}"
            )])
        elif batch.status in (B.Status.IN_STAGE, B.Status.PENDING):
            lines.append(f"\n🔵 {stage_code} da ishlanyapti")
            buttons.append([InlineKeyboardButton(
                "📤 Jo'natish", callback_data=f"{prefix}_send:{batch.pk}"
            )])
            buttons.append([InlineKeyboardButton(
                "❌ Brak", callback_data=f"reject_menu:{batch.pk}"
            )])
        elif batch.status == B.Status.COMPLETED:
            lines.append("\n✅ Yakunlangan.")
        elif batch.status == B.Status.REJECTED:
            lines.append("\n❌ Brak qilingan.")

        return "\n".join(lines), InlineKeyboardMarkup(buttons) if buttons else None

    async def cb_accept(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()

        user = await get_user(query.from_user.id)
        if not user or not user.stage or user.stage.code != stage_code:
            await query.answer(f"⛔ Faqat {stage_code} operatorlari.", show_alert=True)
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
            f"👤 {batch.customer}  |  ⚖️ {batch.weight_kg} kg",
            parse_mode="HTML",
        )

    async def cb_send(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()

        user = await get_user(query.from_user.id)
        if not user or not user.stage or user.stage.code != stage_code:
            await query.answer("⛔ Ruxsat yo'q.", show_alert=True)
            return

        batch = await get_batch(pk_from(query.data))
        if not batch:
            await query.answer("Partiya topilmadi.", show_alert=True)
            return

        from apps.core.models import Stage
        stages = [
            s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")
            if s.code != stage_code
        ]
        if not stages:
            await query.answer("Jo'natish uchun bo'lim topilmadi.", show_alert=True)
            return

        all_btns = [
            InlineKeyboardButton(s.name, callback_data=f"{prefix}_send_to:{batch.pk}:{s.pk}")
            for s in stages
        ]
        rows = [all_btns[i:i + 3] for i in range(0, len(all_btns), 3)]
        rows.append([InlineKeyboardButton("❌ Bekor", callback_data=f"{prefix}_cancel:{batch.pk}")])

        await query.edit_message_text(
            f"📤 <b>{batch.code}</b> — qayerga jo'natish?\n\nBo'limni tanlang:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(rows),
        )

    async def cb_send_to(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()

        user = await get_user(query.from_user.id)
        if not user or not user.stage or user.stage.code != stage_code:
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
            f"📤 <b>Jo'natishni tasdiqlang</b>\n\n"
            f"📦 Partiya: <b>{batch.code}</b>\n"
            f"👤 Mijoz: {batch.customer}\n"
            f"🧵 Artikul: {batch.artikul or '—'}\n"
            f"⚖️ Og'irlik: {batch.weight_kg} kg\n"
            f"🔢 Rulon: {batch.rolik_soni} ta\n\n"
            f"➡️ <b>{stage.name}</b> ga jo'natiladi",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"{prefix}_confirm:{batch.pk}:{stage.pk}"),
                InlineKeyboardButton("🔙 Ortga", callback_data=f"{prefix}_send:{batch.pk}"),
            ]]),
        )

    async def cb_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer()

        user = await get_user(query.from_user.id)
        if not user or not user.stage or user.stage.code != stage_code:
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

    async def cb_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        query = update.callback_query
        await query.answer("Bekor qilindi.")
        await query.edit_message_reply_markup(reply_markup=None)

    return {
        "handle_qabul": handle_qabul,
        "handle_send":  handle_send,
        "qr_screen":    qr_screen,
        "cb_accept":    cb_accept,
        "cb_send":      cb_send,
        "cb_send_to":   cb_send_to,
        "cb_confirm":   cb_confirm,
        "cb_cancel":    cb_cancel,
    }


def get_handlers(stage_code: str) -> dict:
    return _registry[stage_code]


def register(app, stage_code: str, prefix: str) -> None:
    """Handlerlarni yaratib, applicationga bog'laydi."""
    from telegram.ext import CallbackQueryHandler

    h = _build(stage_code, prefix)
    _registry[stage_code] = h

    app.add_handler(CallbackQueryHandler(h["cb_accept"],  pattern=rf"^{prefix}_accept:\d+$"))
    app.add_handler(CallbackQueryHandler(h["cb_send"],    pattern=rf"^{prefix}_send:\d+$"))
    app.add_handler(CallbackQueryHandler(h["cb_send_to"], pattern=rf"^{prefix}_send_to:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(h["cb_confirm"], pattern=rf"^{prefix}_confirm:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(h["cb_cancel"],  pattern=rf"^{prefix}_cancel:\d+$"))


# Mavjud stage code → prefix juftliklari
SIMPLE_STAGES = {
    "RAM":    "ram",
    "PECHAT": "pechat",
    "SANFOR": "sanfor",
}

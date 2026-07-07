"""
Umumiy ro'yxat handlerlari va eski QC menyusi.

handle_transit_list   — "📥 Qabul kutilayotganlar" tugmasi
handle_in_stage_list  — "🔵 ...da ishlayotganlar" tugmasi
cb_qc_menu            — qc_menu:{pk} — standart klaviaturadagi tugma uchun
"""

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .base import get_user, get_batch, pk_from

logger = logging.getLogger(__name__)


def _batches_keyboard(batches, action: str, label: str = "") -> InlineKeyboardMarkup:
    btn_label = label or {
        "accept":   "✅ Qabul",
        "done":     "✓ Bajarildi",
        "send_menu":"📤 Jo'natish",
        "qc_menu":  "🔍 Natija",
    }.get(action, action)

    rows = []
    for b in batches:
        display = f"{b.code} · {b.customer} · {b.weight_kg}kg"
        rows.append([
            InlineKeyboardButton(f"📦 {display}", callback_data=f"info:{b.pk}"),
            InlineKeyboardButton(btn_label,        callback_data=f"{action}:{b.pk}"),
        ])
    return InlineKeyboardMarkup(rows)


async def handle_transit_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📥 Qabul kutilayotganlar — IN_TRANSIT partiyalar."""
    from apps.core.models import Batch

    user = await get_user(update.effective_user.id)
    if not user or not user.stage_id:
        await update.message.reply_text("⛔ Ruxsat yo'q yoki bo'lim biriktirilmagan.")
        return

    batches = [
        b async for b in Batch.objects.select_related("current_stage").filter(
            status=Batch.Status.IN_TRANSIT,
            current_stage=user.stage,
        ).order_by("-created_at")[:15]
    ]

    if not batches:
        await update.message.reply_text(
            f"✅ <b>{user.stage.name}</b>da qabul kutilayotgan partiya yo'q.",
            parse_mode="HTML",
        )
        return

    await update.message.reply_text(
        f"📥 <b>{user.stage.name} — qabul kutilayotganlar</b> ({len(batches)} ta)\n\nPartiyani tanlang 👇",
        parse_mode="HTML",
        reply_markup=_batches_keyboard(batches, action="accept"),
    )


async def handle_in_stage_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """🔵 Bo'limda ishlayotganlar — IN_STAGE + PENDING partiyalar."""
    from apps.core.models import Batch

    user = await get_user(update.effective_user.id)
    if not user or not user.stage_id:
        await update.message.reply_text("⛔ Ruxsat yo'q yoki bo'lim biriktirilmagan.")
        return

    stage_code = user.stage.code

    in_stage = [
        b async for b in Batch.objects.select_related("current_stage").filter(
            status=Batch.Status.IN_STAGE, current_stage=user.stage,
        ).order_by("-created_at")[:15]
    ]
    pending = [
        b async for b in Batch.objects.select_related("current_stage").filter(
            status=Batch.Status.PENDING, current_stage=user.stage,
        ).order_by("-created_at")[:15]
    ]

    if not in_stage and not pending:
        await update.message.reply_text(
            f"✅ <b>{user.stage.name}</b>da hozir partiya yo'q.", parse_mode="HTML",
        )
        return

    if in_stage:
        if stage_code == "QC":
            action, label = "qc_menu", "🔍 Natija"
        elif stage_code == "OCHMA":
            action, label = "send_menu", "📤 Jo'natish"
        else:
            action, label = "done", "✓ Bajarildi"

        await update.message.reply_text(
            f"🔵 <b>{user.stage.name}da ishlayotganlar</b> ({len(in_stage)} ta)\n\nPartiyani tanlang 👇",
            parse_mode="HTML",
            reply_markup=_batches_keyboard(in_stage, action=action, label=label),
        )

    if pending:
        await update.message.reply_text(
            f"⏳ <b>Jo'natishga tayyor</b> ({len(pending)} ta)\n\nPartiyani tanlang 👇",
            parse_mode="HTML",
            reply_markup=_batches_keyboard(pending, action="send_menu", label="📤 Jo'natish"),
        )


async def cb_qc_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """qc_menu:{pk} — standart ro'yxatdan QC natija tanlash."""
    query = update.callback_query
    await query.answer()

    batch = await get_batch(pk_from(query.data))
    if not batch:
        await query.answer("Partiya topilmadi.", show_alert=True)
        return

    await query.message.reply_text(
        f"🔍 <b>{batch.code}</b> — QC natijasi:\n\nQuyidagilardan birini tanlang:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("✅ OK — Upakovkaga",      callback_data=f"qc_ok:{batch.pk}")],
            [InlineKeyboardButton("🔧 Tamir — bo'lim tanlash", callback_data=f"qc_tamir:{batch.pk}")],
            [InlineKeyboardButton("❌ Brak",                  callback_data=f"reject_menu:{batch.pk}")],
        ]),
    )

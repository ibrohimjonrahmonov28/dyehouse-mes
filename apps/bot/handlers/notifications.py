"""
Push xabarnomalar — batch kelganda, user tasdiqlanganda yuboriladi.
"""

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

logger = logging.getLogger(__name__)

# Bo'lim kodi → qabul callback prefiksi
_STAGE_ACCEPT_PREFIX = {
    "BOYASH":   "boyash",
    "OCHMA":    "ochma",
    "QC":       "qc",
    "RAM":      "ram",
    "PECHAT":   "pechat",
    "SANFOR":   "sanfor",
}


async def notify_stage_arrival(bot, batch, stage) -> None:
    """
    Batch bo'limga kelganda o'sha bo'limdagi BARCHA
    tasdiqlangan operatorlarga Telegram xabar yuborish.
    Xabarda "Qabul qilish" inline tugmasi ham bo'ladi.
    """
    from apps.accounts.models import User

    operators = [
        u async for u in User.objects.filter(
            stage=stage,
            is_approved=True,
        ).exclude(telegram_id__isnull=True).exclude(telegram_id=0)
    ]

    if not operators:
        return

    lines = [
        f"📥 <b>Sizga yangi partiya keldi!</b>",
        f"🏭 Bo'lim: <b>{stage.name}</b>",
        f"",
        f"📦 <b>{batch.code}</b>",
        f"👤 {batch.customer}",
    ]
    if batch.fabric_type:
        lines.append(f"🧵 {batch.fabric_type}")
    if batch.color_code:
        lines.append(f"🎨 {batch.color_code}" + (f" · {batch.rang_tuni}" if batch.rang_tuni else ""))
    lines.append(f"⚖️ {batch.weight_kg} kg  |  🔢 {batch.rolik_soni} rolik")
    if batch.diqqat:
        lines.append(f"\n⚠️ <b>Diqqat:</b> {batch.diqqat}")
    lines.append(f"\n👇 Qabul qilish uchun tugmani bosing:")

    text = "\n".join(lines)

    prefix = _STAGE_ACCEPT_PREFIX.get(stage.code)
    keyboard = None
    if prefix:
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Qabul qilish", callback_data=f"{prefix}_accept:{batch.pk}")
        ]])

    for op in operators:
        try:
            await bot.send_message(
                chat_id=op.telegram_id,
                text=text,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
        except Exception as exc:
            logger.warning("notify_stage_arrival: user %s ga yuborib bo'lmadi: %s", op.telegram_id, exc)


async def notify_user_approved(bot, user) -> None:
    """Operator tasdiqlanganida unga xabar yuborish."""
    if not user.telegram_id:
        return

    from apps.bot.keyboards import main_menu_keyboard

    stage_name = user.stage.name if user.stage_id else "Noma'lum"
    stage_code = user.stage.code if user.stage_id else ""
    try:
        await bot.send_message(
            chat_id=user.telegram_id,
            text=(
                f"✅ <b>Tabriklaymiz! So'rovingiz tasdiqlandi!</b>\n\n"
                f"👤 {user.full_name}\n"
                f"🏭 Bo'lim: <b>{stage_name}</b>\n\n"
                f"Endi ishni boshlashingiz mumkin 👇"
            ),
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(stage_name, stage_code),
        )
    except Exception as exc:
        logger.warning("notify_user_approved: %s ga yuborib bo'lmadi: %s", user.telegram_id, exc)


async def notify_user_rejected(bot, user) -> None:
    """Operator rad etilganida unga xabar yuborish."""
    if not user.telegram_id:
        return
    try:
        await bot.send_message(
            chat_id=user.telegram_id,
            text=(
                "❌ <b>So'rovingiz rad etildi.</b>\n\n"
                "Muammo bo'lsa admin bilan bog'laning.\n"
                "Qayta urinish uchun /start bosing."
            ),
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.warning("notify_user_rejected: %s ga yuborib bo'lmadi: %s", user.telegram_id, exc)

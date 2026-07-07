"""
QR kod skanerlash — rasm yuborilganda ishga tushadi.
Batch topib, bo'limga qarab tegishli amal tugmalarini ko'rsatadi.
"""

import io
import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

from .base import get_user, get_batch, batch_info

logger = logging.getLogger(__name__)


async def handle_qr_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Foydalanuvchi QR kod rasmini yuboradi."""
    user = await get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("⛔ Siz hali tasdiqlanmadingiz. /start bosing.")
        return

    msg = await update.message.reply_text("🔍 QR kod o'qilmoqda...")

    photo = update.message.photo[-1]
    tg_file = await context.bot.get_file(photo.file_id)

    buf = io.BytesIO()
    await tg_file.download_to_memory(buf)
    buf.seek(0)

    try:
        from PIL import Image
        from pyzbar.pyzbar import decode as qr_decode
        decoded = qr_decode(Image.open(buf))
    except Exception as exc:
        logger.warning("QR o'qishda xato: %s", exc)
        await msg.edit_text("❌ Rasmni o'qib bo'lmadi. Qaytadan urinib ko'ring.")
        return

    if not decoded:
        await msg.edit_text(
            "❌ QR kod topilmadi.\n\n"
            "💡 Rasmni yaqinroqdan, aniq va tekis tushiring."
        )
        return

    qr_data = decoded[0].data.decode("utf-8")
    match = re.search(r"/batches/(\d+)/", qr_data)
    if not match:
        await msg.edit_text(
            f"❌ Noto'g'ri QR kod.\n<code>{qr_data}</code>",
            parse_mode="HTML",
        )
        return

    batch = await get_batch(int(match.group(1)))
    if not batch:
        await msg.edit_text("❌ Bu partiya tizimda topilmadi.")
        return

    stage_code = batch.current_stage.code if batch.current_stage else ""
    stage_match = user.stage_id and batch.current_stage_id == user.stage_id

    # BOYASH — alohida oqim
    if stage_match and stage_code == "BOYASH":
        from .boyash import boyash_qr_screen
        text, keyboard = await boyash_qr_screen(batch)
        await msg.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
        return

    # OCHMA — alohida oqim
    if stage_match and stage_code == "OCHMA":
        from .ochma import ochma_qr_screen
        text, keyboard = await ochma_qr_screen(batch)
        await msg.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
        return

    # RAM / PECHAT / SANFOR — bir xil oqim
    if stage_match and stage_code in ("RAM", "PECHAT", "SANFOR"):
        from .simple_stage import get_handlers
        text, keyboard = await get_handlers(stage_code)["qr_screen"](batch)
        await msg.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
        return

    # QC — alohida oqim
    if stage_match and stage_code == "QC":
        from .qc import qc_qr_screen
        text, keyboard = await qc_qr_screen(batch)
        await msg.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
        return

    # UPAKOVKA — alohida oqim
    if stage_match and stage_code == "UPAKOVKA":
        from .upakovka import upakovka_qr_screen
        text, keyboard = await upakovka_qr_screen(batch)
        await msg.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
        return

    # Boshqa bo'limlar — standart tugmalar
    keyboard = _qr_keyboard(batch, user, stage_match, stage_code)

    status_emoji = {
        "pending": "⏳", "in_transit": "🚚", "in_stage": "🔵",
        "completed": "✅", "rejected": "❌",
    }.get(batch.status, "📦")

    await msg.edit_text(
        f"{status_emoji} <b>Partiya topildi!</b>\n\n{batch_info(batch)}",
        parse_mode="HTML",
        reply_markup=keyboard,
    )


def _qr_keyboard(batch, _user, stage_match: bool, stage_code: str) -> InlineKeyboardMarkup | None:
    """Batch holatiga qarab tegishli tugmalar."""
    from apps.core.models import Batch as B

    buttons = []

    if stage_match:
        if batch.status == B.Status.IN_TRANSIT:
            buttons.append([InlineKeyboardButton("✅ Qabul qilish", callback_data=f"accept:{batch.pk}")])

        elif batch.status in (B.Status.IN_STAGE, B.Status.PENDING):
            if stage_code == "QC":
                buttons.append([InlineKeyboardButton("🔍 QC Natija", callback_data=f"qc_menu:{batch.pk}")])
            elif stage_code == "UPAKOVKA":
                buttons.append([InlineKeyboardButton("📦 Yakunlash", callback_data=f"upakovka_finish:{batch.pk}")])
            elif stage_code == "OCHMA":
                buttons.append([InlineKeyboardButton("📤 Jo'natish", callback_data=f"send_menu:{batch.pk}")])
            else:
                buttons.append([InlineKeyboardButton("📤 Jo'natish", callback_data=f"send_menu:{batch.pk}")])
                if batch.status == B.Status.IN_STAGE:
                    buttons.append([InlineKeyboardButton("✓ Bajarildi", callback_data=f"done:{batch.pk}")])

            buttons.append([InlineKeyboardButton("❌ Brak", callback_data=f"reject_menu:{batch.pk}")])

    return InlineKeyboardMarkup(buttons) if buttons else None

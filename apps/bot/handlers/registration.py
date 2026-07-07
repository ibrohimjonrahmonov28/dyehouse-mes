"""
Ro'yxatdan o'tish oqimi (ConversationHandler):

  /start
    → WAITING_NAME   : ismni kiritish
    → WAITING_PHONE  : telefon raqamni ulashish
    → WAITING_STAGE  : bo'limni tanlash (inline tugma)
    → END            : superadmin tasdiqlashini kutish

Django ORM ni to'g'ridan-to'g'ri chaqirish uchun Django setup bo'lishi kerak.
Bu management command orqali ishga tushirilganda avtomatik bo'ladi.
"""

import logging

import django
from django.conf import settings as django_settings
from telegram import Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    filters,
    ContextTypes,
)

from apps.bot.keyboards import phone_keyboard, stages_keyboard, remove_keyboard
from apps.bot.states import WAITING_NAME, WAITING_PHONE, WAITING_STAGE

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _notify_superadmin(context: ContextTypes.DEFAULT_TYPE, user) -> None:
    """Superadminga yangi so'rov haqida xabar yuborish."""
    superadmin_id = django_settings.TELEGRAM_SUPERADMIN_ID
    if not superadmin_id:
        return

    stage_name = user.stage.name if user.stage else "Noma'lum"
    text = (
        f"🆕 <b>Yangi ro'yxat so'rovi</b>\n\n"
        f"👤 Ism: {user.full_name}\n"
        f"📱 Telefon: {user.phone_number}\n"
        f"🏭 Bo'lim: {stage_name}\n"
        f"🔗 Telegram: @{user.telegram_username or 'yo\'q'}\n\n"
        f"✅ Tasdiqlash uchun Django admin paneliga o'ting:\n"
        f"/admin/accounts/user/{user.pk}/change/"
    )
    try:
        await context.bot.send_message(
            chat_id=superadmin_id,
            text=text,
            parse_mode="HTML",
        )
    except Exception as exc:
        logger.warning("Superadminga xabar yuborib bo'lmadi: %s", exc)


# ---------------------------------------------------------------------------
# /start
# ---------------------------------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    from apps.accounts.models import User

    tg_user = update.effective_user
    telegram_id = tg_user.id

    # Allaqachon ro'yxatdan o'tganmi?
    try:
        user = await User.objects.select_related("stage").aget(telegram_id=telegram_id)
        if user.is_approved:
            from apps.bot.keyboards import main_menu_keyboard
            stage_name = user.stage.name if user.stage_id else "Noma'lum"
            stage_code = user.stage.code if user.stage_id else ""
            await update.message.reply_text(
                f"✅ Siz allaqachon tasdiqlangansiz!\n"
                f"🏭 Bo'lingiz: <b>{stage_name}</b>\n\n"
                f"Ishni davom ettiring 👇",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(stage_name, stage_code),
            )
        else:
            await update.message.reply_text(
                "⏳ So'rovingiz yuborilgan. Superadmin tasdiqlashini kuting.\n\n"
                "Tasdiqlangach, sizga xabar yuboriladi."
            )
        return ConversationHandler.END
    except User.DoesNotExist:
        pass

    # Yangi foydalanuvchi — ro'yxat boshlash
    await update.message.reply_text(
        "👋 <b>Rangxona Elektron tizimiga xush kelibsiz!</b>\n\n"
        "Ro'yxatdan o'tish uchun bir necha savolga javob bering.\n\n"
        "📝 Ism va familiyangizni kiriting:",
        parse_mode="HTML",
        reply_markup=remove_keyboard(),
    )
    return WAITING_NAME


# ---------------------------------------------------------------------------
# Ism
# ---------------------------------------------------------------------------

async def received_name(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    name = update.message.text.strip()
    if len(name) < 3:
        await update.message.reply_text("❌ Iltimos, to'liq ism-familiyangizni kiriting (kamida 3 harf).")
        return WAITING_NAME

    context.user_data["full_name"] = name

    await update.message.reply_text(
        f"✅ Rahmat, <b>{name}</b>!\n\n"
        f"📱 Endi telefon raqamingizni ulashing:",
        parse_mode="HTML",
        reply_markup=phone_keyboard(),
    )
    return WAITING_PHONE


# ---------------------------------------------------------------------------
# Telefon
# ---------------------------------------------------------------------------

async def received_phone(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    contact = update.message.contact
    if not contact:
        await update.message.reply_text(
            "❌ Iltimos, pastdagi tugmani bosib telefon raqamingizni ulashing.",
            reply_markup=phone_keyboard(),
        )
        return WAITING_PHONE

    # Faqat o'z raqamini yuborishi kerak
    if contact.user_id != update.effective_user.id:
        await update.message.reply_text(
            "❌ Iltimos, faqat o'z telefon raqamingizni ulashing.",
            reply_markup=phone_keyboard(),
        )
        return WAITING_PHONE

    context.user_data["phone_number"] = contact.phone_number

    from apps.core.models import Stage
    stages = [s async for s in Stage.objects.filter(is_active=True).order_by("order", "name")]

    if not stages:
        await update.message.reply_text(
            "⚠️ Hozircha bo'limlar kiritilmagan. Admin bilan bog'laning.",
            reply_markup=remove_keyboard(),
        )
        return ConversationHandler.END

    await update.message.reply_text(
        "🏭 O'zingiz ishlaydigan bo'limni tanlang:",
        reply_markup=stages_keyboard(stages),
    )
    return WAITING_STAGE


# ---------------------------------------------------------------------------
# Bo'lim tanlash
# ---------------------------------------------------------------------------

async def received_stage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    query = update.callback_query
    await query.answer()

    data = query.data  # "stage_<pk>"
    try:
        stage_pk = int(data.split("_")[1])
    except (IndexError, ValueError):
        await query.edit_message_text("❌ Xatolik yuz berdi. /start dan qaytadan boshlang.")
        return ConversationHandler.END

    from apps.core.models import Stage
    from apps.accounts.models import User

    try:
        stage = await Stage.objects.aget(pk=stage_pk, is_active=True)
    except Stage.DoesNotExist:
        await query.edit_message_text("❌ Bu bo'lim topilmadi. /start dan qaytadan boshlang.")
        return ConversationHandler.END

    tg_user = update.effective_user
    full_name = context.user_data.get("full_name", tg_user.full_name or "")
    phone_number = context.user_data.get("phone_number", "")

    # Username ni Django username sifatida ishlatamiz (unique bo'lishi uchun tg id)
    username = f"tg_{tg_user.id}"

    user, created = await User.objects.aget_or_create(
        telegram_id=tg_user.id,
        defaults={
            "username": username,
            "full_name": full_name,
            "phone_number": phone_number,
            "telegram_username": tg_user.username or "",
            "stage": stage,
            "role": User.Role.OPERATOR,
            "is_approved": False,
        },
    )

    if not created:
        # Mavjud foydalanuvchi ma'lumotlarini yangilash
        user.full_name = full_name
        user.phone_number = phone_number
        user.telegram_username = tg_user.username or ""
        user.stage = stage
        await user.asave(update_fields=["full_name", "phone_number", "telegram_username", "stage"])

    await query.edit_message_text(
        f"✅ <b>So'rovingiz qabul qilindi!</b>\n\n"
        f"👤 Ism: {full_name}\n"
        f"🏭 Bo'lim: {stage.name}\n\n"
        f"⏳ Superadmin tasdiqlashini kuting. Tasdiqlangach, sizga xabar yuboriladi.",
        parse_mode="HTML",
    )

    await _notify_superadmin(context, user)
    context.user_data.clear()
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# Bekor qilish
# ---------------------------------------------------------------------------

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.clear()
    await update.message.reply_text(
        "❌ Ro'yxat bekor qilindi. Qaytadan boshlash uchun /start bosing.",
        reply_markup=remove_keyboard(),
    )
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# ConversationHandler yig'ish
# ---------------------------------------------------------------------------

def get_registration_handler() -> ConversationHandler:
    return ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            WAITING_NAME: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, received_name),
            ],
            WAITING_PHONE: [
                MessageHandler(filters.CONTACT, received_phone),
                MessageHandler(filters.TEXT & ~filters.COMMAND, received_phone),
            ],
            WAITING_STAGE: [
                CallbackQueryHandler(received_stage, pattern=r"^stage_\d+$"),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
        per_message=False,
    )

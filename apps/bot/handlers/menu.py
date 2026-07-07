"""
Statistika handleri — bo'limga qarab turli ma'lumot ko'rsatadi.
"""

import logging

from asgiref.sync import sync_to_async
from telegram import Update
from telegram.ext import ContextTypes

logger = logging.getLogger(__name__)


async def handle_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    from apps.accounts.models import User

    tg_id = update.effective_user.id
    try:
        user = await User.objects.select_related("stage").aget(
            telegram_id=tg_id, is_approved=True
        )
    except User.DoesNotExist:
        await update.message.reply_text("⛔ Siz hali tasdiqlanmadingiz.")
        return

    if user.role == User.Role.SUPERADMIN:
        await _send_overall_stats(update)
    elif user.stage and user.stage.code == "OCHMA":
        await _send_ochma_stats(update, user)
    else:
        await update.message.reply_text("📊 Statistika hozircha mavjud emas.")


async def _send_overall_stats(update: Update) -> None:
    """Superadmin uchun umumiy fabrika statistikasi."""
    from apps.services.analytics_service import AnalyticsService

    summary = await sync_to_async(AnalyticsService.overall_summary)()
    text = (
        f"📊 <b>Bugungi holat</b>\n\n"
        f"⏳ Kutmoqda: {summary['pending']}\n"
        f"🚚 Yo'lda: {summary['in_transit']}\n"
        f"🔵 Ishlanmoqda: {summary['in_stage']}\n"
        f"✅ Bugun yakunlandi: {summary['completed_today']}\n"
        f"❌ Bugun brak: {summary['rejected_today']}\n"
        f"📦 Jami faol: {summary['total_active']}"
    )
    await update.message.reply_text(text, parse_mode="HTML")


async def _send_ochma_stats(update: Update, user) -> None:
    """OCHMA operatori uchun — o'zi jo'natgan partiyalar statistikasi."""
    from django.db.models import Count
    from django.utils import timezone
    from apps.core.models import BatchTransition

    today = timezone.now().date()

    base_qs = BatchTransition.objects.filter(
        actor=user,
        action=BatchTransition.Action.SEND,
        from_stage=user.stage,
    ).select_related("to_stage")

    total = await base_qs.acount()
    today_count = await base_qs.filter(timestamp__date=today).acount()

    # Bo'limlar bo'yicha taqsimlash (jami)
    by_stage = [
        row async for row in (
            base_qs
            .values("to_stage__name")
            .annotate(cnt=Count("id"))
            .order_by("-cnt")
        )
    ]

    lines = [
        f"📊 <b>Mening jo'natmalarim</b>",
        f"",
        f"📅 Bugun: <b>{today_count}</b> ta",
        f"📦 Jami: <b>{total}</b> ta",
    ]

    if by_stage:
        lines.append("")
        lines.append("🏭 <b>Qaysi bo'limlarga:</b>")
        for row in by_stage:
            lines.append(f"  • {row['to_stage__name']}: {row['cnt']} ta")

    await update.message.reply_text("\n".join(lines), parse_mode="HTML")

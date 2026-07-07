"""
Barcha handlerlar uchun umumiy yordamchi funksiyalar.
"""

import logging

logger = logging.getLogger(__name__)


async def get_user(tg_id: int):
    """Tasdiqlangan operatorni olish. Topilmasa None."""
    from apps.accounts.models import User
    try:
        return await User.objects.select_related("stage").aget(
            telegram_id=tg_id, is_approved=True
        )
    except User.DoesNotExist:
        return None


async def get_batch(pk: int):
    """Batch ni current_stage bilan olish. Topilmasa None."""
    from apps.core.models import Batch
    try:
        return await Batch.objects.select_related("current_stage").aget(pk=pk)
    except Batch.DoesNotExist:
        return None


def batch_info(batch) -> str:
    """Partiya haqida qisqa matn."""
    lines = [f"📦 <b>{batch.code}</b>"]
    if batch.customer:
        lines.append(f"👤 {batch.customer}")
    if batch.artikul:
        lines.append(f"🏷 {batch.artikul}")
    if batch.fabric_type:
        lines.append(f"🧵 {batch.fabric_type}")
    if batch.color_code:
        lines.append(f"🎨 {batch.color_code}" + (f" · {batch.rang_tuni}" if batch.rang_tuni else ""))
    lines.append(f"⚖️ {batch.weight_kg} kg  |  🔢 {batch.rolik_soni} rolik")
    if batch.current_stage:
        lines.append(f"🏭 {batch.current_stage.name}")
    if batch.diqqat:
        lines.append(f"\n⚠️ <b>Diqqat:</b> {batch.diqqat}")
    return "\n".join(lines)


async def no_permission(query_or_msg, text="⛔ Ruxsat yo'q."):
    """Ruxsat yo'qligini bildirish."""
    try:
        await query_or_msg.answer(text, show_alert=True)
    except Exception:
        try:
            await query_or_msg.reply_text(text)
        except Exception:
            pass


def pk_from(data: str, index: int = 1) -> int:
    """Callback data dan pk ni olish: 'action:123' → 123."""
    return int(data.split(":")[index])

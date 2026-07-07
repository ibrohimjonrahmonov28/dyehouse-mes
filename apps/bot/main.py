"""
Bot ishga tushirish.
`python manage.py run_bot` orqali chaqiriladi.
"""

import logging
import warnings

warnings.filterwarnings("ignore", category=UserWarning, module="telegram")

from telegram import Update
from telegram.ext import Application, CallbackQueryHandler, MessageHandler, filters

logger = logging.getLogger(__name__)


def create_app(token: str) -> Application:
    from apps.bot.handlers.registration import get_registration_handler
    from apps.bot.handlers.menu import handle_stats
    from apps.bot.handlers.qr import handle_qr_photo
    from apps.bot.handlers.simple_stage import register as ss_register, get_handlers as ss_get, SIMPLE_STAGES
    from apps.bot.handlers.common import (
        cb_info, cb_accept, cb_done,
        cb_send_menu, cb_send_to, cb_send_confirm, cb_send_back, cb_cancel_send,
        cb_reject_menu, cb_reject_confirm,
    )
    from apps.bot.handlers.ochma import (
        cb_ochma_accept, cb_ochma_send, cb_ochma_send_to,
        cb_ochma_confirm, cb_ochma_cancel,
    )
    from apps.bot.handlers.boyash import (
        handle_boyash_qabul, handle_boyash_qozon, handle_boyash_send,
        cb_boyash_accept, cb_boyash_qozon_menu, cb_boyash_busy,
        cb_boyash_qozon_ask, cb_boyash_qozon_set, cb_boyash_done,
        cb_boyash_send, cb_boyash_send_to, cb_boyash_confirm, cb_boyash_cancel,
    )
    from apps.bot.handlers.batches import (
        handle_transit_list, handle_in_stage_list, cb_qc_menu,
    )
    from apps.bot.handlers.qc import (
        handle_qc_qabul, handle_qc_send,
        cb_qc_accept, cb_qc_result, cb_qc_ok,
        cb_qc_tamir, cb_qc_tamir_to, cb_qc_tamir_confirm,
        cb_qc_brak, cb_qc_brak_confirm,
    )
    from apps.bot.handlers.upakovka import (
        handle_upakovka_send,
        cb_upakovka_send, cb_upakovka_confirm, cb_upakovka_cancel,
    )

    async def _handle_send_button(update, context):
        """📤 Jo'natish — stage ga qarab dispatch."""
        from apps.bot.handlers.base import get_user
        from apps.bot.handlers.ochma import handle_ochma_send_menu
        user = await get_user(update.effective_user.id)
        if not user or not user.stage:
            return
        code = user.stage.code
        if code == "OCHMA":
            await handle_ochma_send_menu(update, context)
        elif code == "BOYASH":
            await handle_boyash_send(update, context)
        elif code in SIMPLE_STAGES:
            await ss_get(code)["handle_send"](update, context)
        elif code == "QC":
            await handle_qc_send(update, context)
        elif code == "UPAKOVKA":
            await handle_upakovka_send(update, context)

    async def _handle_qabul_button(update, context):
        """📥 Qabul qilish — stage ga qarab dispatch."""
        from apps.bot.handlers.base import get_user
        user = await get_user(update.effective_user.id)
        if not user or not user.stage:
            return
        code = user.stage.code
        if code == "BOYASH":
            await handle_boyash_qabul(update, context)
        elif code in SIMPLE_STAGES:
            await ss_get(code)["handle_qabul"](update, context)
        elif code == "QC":
            await handle_qc_qabul(update, context)

    app = Application.builder().token(token).build()

    # Ro'yxat oqimi (birinchi bo'lishi shart)
    app.add_handler(get_registration_handler())

    # ── Umumiy menyu tugmalari ─────────────────────────────
    app.add_handler(MessageHandler(filters.Regex(r"^📥 Qabul kutilayotganlar$"), handle_transit_list))
    app.add_handler(MessageHandler(filters.Regex(r"^🔵 .+da ishlayotganlar$"),  handle_in_stage_list))
    app.add_handler(MessageHandler(filters.Regex(r"^📊 Statistika$"),           handle_stats))

    # ── Dispatch tugmalari ─────────────────────────────────
    app.add_handler(MessageHandler(filters.Regex(r"^📤 Jo'natish$"),    _handle_send_button))
    app.add_handler(MessageHandler(filters.Regex(r"^📥 Qabul qilish$"), _handle_qabul_button))

    # ── BOYASH maxsus tugma ────────────────────────────────
    app.add_handler(MessageHandler(filters.Regex(r"^🫕 Qozonga joylash$"), handle_boyash_qozon))

    # QR kod skanerlash
    app.add_handler(MessageHandler(filters.PHOTO, handle_qr_photo))

    # ── RAM / PECHAT / SANFOR — simple_stage factory ──────
    for code, prefix in SIMPLE_STAGES.items():
        ss_register(app, code, prefix)

    # ── OCHMA callback'lar ─────────────────────────────────
    app.add_handler(CallbackQueryHandler(cb_ochma_accept,  pattern=r"^ochma_accept:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_ochma_send,    pattern=r"^ochma_send:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_ochma_send_to, pattern=r"^ochma_send_to:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_ochma_confirm, pattern=r"^ochma_confirm:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_ochma_cancel,  pattern=r"^ochma_cancel:\d+$"))

    # ── BOYASH callback'lar ────────────────────────────────
    app.add_handler(CallbackQueryHandler(cb_boyash_accept,     pattern=r"^boyash_accept:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_qozon_menu, pattern=r"^boyash_qozon_menu:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_busy,       pattern=r"^boyash_busy:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_qozon_ask,  pattern=r"^boyash_qozon_ask:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_qozon_set,  pattern=r"^boyash_qozon_set:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_done,       pattern=r"^boyash_done:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_send,       pattern=r"^boyash_send:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_send_to,    pattern=r"^boyash_send_to:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_confirm,    pattern=r"^boyash_confirm:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_boyash_cancel,     pattern=r"^boyash_cancel:\d+$"))

    # ── Umumiy callback'lar ────────────────────────────────
    app.add_handler(CallbackQueryHandler(cb_info,           pattern=r"^info:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_accept,         pattern=r"^accept:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_done,           pattern=r"^done:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_send_menu,      pattern=r"^send_menu:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_send_to,        pattern=r"^send_to:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_send_confirm,   pattern=r"^send_confirm:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_send_back,      pattern=r"^send_back:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_cancel_send,    pattern=r"^cancel_send:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_reject_menu,    pattern=r"^reject_menu:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_reject_confirm, pattern=r"^reject_confirm:\d+$"))

    # ── UPAKOVKA callback'lar ─────────────────────────────
    app.add_handler(CallbackQueryHandler(cb_upakovka_send,    pattern=r"^upakovka_send:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_upakovka_confirm, pattern=r"^upakovka_confirm:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_upakovka_cancel,  pattern=r"^upakovka_cancel:\d+$"))

    # ── QC callback'lar ───────────────────────────────────
    app.add_handler(CallbackQueryHandler(cb_qc_menu,          pattern=r"^qc_menu:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_accept,        pattern=r"^qc_accept:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_result,        pattern=r"^qc_result:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_ok,            pattern=r"^qc_ok:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_tamir,         pattern=r"^qc_tamir:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_tamir_to,      pattern=r"^qc_tamir_to:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_tamir_confirm, pattern=r"^qc_tamir_confirm:\d+:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_brak,          pattern=r"^qc_brak:\d+$"))
    app.add_handler(CallbackQueryHandler(cb_qc_brak_confirm,  pattern=r"^qc_brak_confirm:\d+$"))

    return app


def run_polling(token: str) -> None:
    app = create_app(token)
    logger.info("Bot polling rejimida ishga tushdi...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)

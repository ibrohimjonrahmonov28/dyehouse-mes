from telegram import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup


def phone_keyboard() -> ReplyKeyboardMarkup:
    """Telefon raqamni ulashish tugmasi."""
    return ReplyKeyboardMarkup(
        [[KeyboardButton("📱 Telefon raqamimni ulashish", request_contact=True)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def stages_keyboard(stages: list) -> InlineKeyboardMarkup:
    """Bo'limlar ro'yxati — inline tugmalar, 2 ta qator."""
    buttons = [
        InlineKeyboardButton(text=stage.name, callback_data=f"stage_{stage.pk}")
        for stage in stages
    ]
    # 2 tali qatorlarga ajratish
    rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return InlineKeyboardMarkup(rows)


def main_menu_keyboard(stage_name: str, stage_code: str = "") -> ReplyKeyboardMarkup:
    """Tasdiqlangan operator uchun asosiy menyu. Bo'limga qarab tugmalar farqlanadi."""
    if stage_code == "OCHMA":
        rows = [
            ["📤 Jo'natish"],
            ["📊 Statistika"],
        ]
    elif stage_code == "BOYASH":
        rows = [
            ["📥 Qabul qilish"],
            ["🫕 Qozonga joylash"],
            ["📤 Jo'natish"],
            ["📊 Statistika"],
        ]
    elif stage_code in ("RAM", "PECHAT", "SANFOR", "QC"):
        rows = [
            ["📥 Qabul qilish"],
            ["📤 Jo'natish"],
            ["📊 Statistika"],
        ]
    elif stage_code == "UPAKOVKA":
        rows = [
            ["📤 Jo'natish"],
            ["📊 Statistika"],
        ]
    else:
        rows = [
            ["📥 Qabul kutilayotganlar"],
            [f"🔵 {stage_name}da ishlayotganlar"],
            ["📊 Statistika"],
        ]
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def remove_keyboard():
    from telegram import ReplyKeyboardRemove
    return ReplyKeyboardRemove()

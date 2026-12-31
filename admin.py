"""لوحة المالك، الحظر والكتم، المشرفون، السجل، الإحصائيات، البلاغات، النسخ الاحتياطي."""

import time
from datetime import datetime, timedelta, timezone

from telebot import types

from core import (OWNER_ID, argument, bot, db, display_name, is_admin, is_group,
                  is_group_admin, is_owner, log, mute_in_group, send)


def stamp(ts):
    # توقيت السعودية
    return datetime.fromtimestamp(ts, timezone(timedelta(hours=3))).strftime("%m-%d %H:%M")


def moderation_target(message):
    """(المستخدم المستهدف، بقية الأمر) بعد التحقق من صلاحية المنفّذ."""
    actor = message.from_user.id
    bot_admin = is_admin(actor)
    if not bot_admin and not is_group_admin(message.chat, actor):
        send(message, "هذا الأمر للمشرفين فقط.")
        return None, []
    words = argument(message).split()
    reply = message.reply_to_message
    if reply and reply.from_user:
        target = reply.from_user.id
    elif words and words[0].isdigit():
        target = int(words.pop(0))
    else:
        send(message, "رد على رسالة العضو أو اكتب رقمه (ID) بعد الأمر.")
        return None, []
    if is_owner(target) or (is_admin(target) and not is_owner(actor)):
        send(message, "لا يمكن تطبيق هذا على المالك أو المشرفين.")
        return None, []
    return target, words


def in_group(message, action):
    if not is_group(message.chat):
        return ""
    try:
        action()
        return " في المجموعة"
    except Exception:
        log.warning("group moderation failed", exc_info=True)
        send(message, "تعذر التنفيذ في المجموعة. تأكد أن البوت مشرف وعنده صلاحية الحظر.")
        return None


@bot.message_handler(commands=["ban", "unban"])
def ban(message):
    target, _ = moderation_target(message)
    if target is None:
        return
    banning = not message.text.startswith("/unban")
    if banning:
        done = in_group(message, lambda: bot.ban_chat_member(message.chat.id, target))
    else:
        done = in_group(message, lambda: bot.unban_chat_member(message.chat.id, target, only_if_banned=True))
    # مشرف المجموعة يحظر من مجموعته فقط، ومشرف البوت يحظر من البوت كله
    if is_admin(message.from_user.id):
        db.set_user(target, "banned", int(banning))
        done = (done or "") + " وفي البوت"
    if done:
        send(message, f"{'⛔️ تم حظر' if banning else '✅ تم فك حظر'} {target}{done}.")


@bot.message_handler(commands=["mute", "unmute"])
def mute(message):
    target, words = moderation_target(message)
    if target is None:
        return
    muting = not message.text.startswith("/unmute")
    minutes = int(words[0]) if words and words[0].isdigit() else 10
    minutes = max(1, min(minutes, 60 * 24 * 30))
    if is_group(message.chat):
        if muting:
            done = in_group(message, lambda: mute_in_group(message.chat.id, target, minutes * 60))
        else:
            done = in_group(message, lambda: bot.restrict_chat_member(
                message.chat.id, target, permissions=bot.get_chat(message.chat.id).permissions))
        if done is None:
            return
    if is_admin(message.from_user.id):
        db.set_user(target, "muted_until", time.time() + minutes * 60 if muting else 0)
    send(message, f"🔇 تم كتم {target} لمدة {minutes} دقيقة." if muting else f"🔊 تم فك كتم {target}.")


# --- المشرفون والاشتراكات (للمالك) ---
def owner_only(message):
    if is_owner(message.from_user.id):
        return True
    send(message, "هذا الأمر للمالك فقط.")
    return False


@bot.message_handler(commands=["addadmin", "deladmin"])
def set_admin(message):
    if not owner_only(message):
        return
    reply = message.reply_to_message
    arg = argument(message)
    if not reply and not arg.isdigit():
        send(message, "رد على رسالة الشخص أو اكتب رقمه بعد الأمر.")
        return
    target = reply.from_user.id if reply else int(arg)
    adding = message.text.startswith("/addadmin")
    db.set_user(target, "is_admin", int(adding))
    send(message, f"{'✅ أضيف' if adding else '➖ أزيل'} المشرف {target}.")


@bot.message_handler(commands=["admins"])
def admins(message):
    if not is_admin(message.from_user.id):
        return send(message, "هذا الأمر للمشرفين فقط.")
    rows = db.all("SELECT id, name FROM users WHERE is_admin = 1")
    send(message, "👮 المشرفون:\n" + ("\n".join(f"{r['name']} — {r['id']}" for r in rows) or "لا يوجد."))


@bot.message_handler(commands=["vip"])
def vip(message):
    if not owner_only(message):
        return
    words = argument(message).split()
    reply = message.reply_to_message
    if reply:
        words.insert(0, str(reply.from_user.id))
    if len(words) < 2 or not words[0].isdigit() or not words[1].isdigit():
        send(message, "مثال: /vip 123456 30  (رقم العضو وعدد الأيام، 0 للإلغاء)")
        return
    target, days = int(words[0]), min(int(words[1]), 3650)
    db.set_user(target, "vip_until", time.time() + days * 86400 if days else 0)
    send(message, f"⭐️ اشتراك {target}: {days} يوم.")


# --- الإحصائيات والسجل والبلاغات ---
def stats_text():
    one = lambda sql, *a: db.one(sql, *a)[0] or 0
    day_ago = time.time() - 86400
    usage = db.all("SELECT kind, SUM(count) AS n FROM usage WHERE day = date('now') GROUP BY kind")
    return "\n".join([
        "📊 الإحصائيات",
        f"المستخدمون: {one('SELECT COUNT(*) FROM users')}",
        f"النشطون آخر 24 ساعة: {one('SELECT COUNT(*) FROM users WHERE last_seen > ?', day_ago)}",
        f"المحظورون: {one('SELECT COUNT(*) FROM users WHERE banned = 1')}",
        f"مشتركو VIP: {one('SELECT COUNT(*) FROM users WHERE vip_until > ?', time.time())}",
        f"البلاغات المفتوحة: {one('SELECT COUNT(*) FROM reports WHERE open = 1')}",
        *[f"طلبات اليوم ({r['kind']}): {r['n']}" for r in usage],
    ])


def log_text(chat_id=None):
    where, args = ("WHERE chat_id = ?", (chat_id,)) if chat_id else ("", ())
    rows = db.all(f"SELECT * FROM events {where} ORDER BY id DESC LIMIT 20", *args)
    kinds = {"join": "➡️ دخل", "leave": "⬅️ خرج", "start": "🆕 بدأ البوت"}
    lines = [f"{stamp(r['ts'])} {kinds[r['kind']]}: {r['name']} ({r['user_id']})" for r in rows]
    return "📒 السجل:\n" + ("\n".join(lines) or "فارغ.")


def reports_text():
    rows = db.all("SELECT * FROM reports WHERE open = 1 ORDER BY id DESC LIMIT 10")
    lines = [f"#{r['id']} من {r['user_id']}: {r['text'][:300]}" for r in rows]
    return "🚨 البلاغات:\n" + ("\n".join(lines) + "\n\nلإغلاق بلاغ: /close رقمه" if lines else "لا يوجد.")


@bot.message_handler(commands=["stats"])
def stats(message):
    send(message, stats_text() if is_admin(message.from_user.id) else "هذا الأمر للمشرفين فقط.")


@bot.message_handler(commands=["log"])
def show_log(message):
    if is_admin(message.from_user.id):
        send(message, log_text(message.chat.id if is_group(message.chat) else None))
    elif is_group_admin(message.chat, message.from_user.id):
        send(message, log_text(message.chat.id))
    else:
        send(message, "هذا الأمر للمشرفين فقط.")


@bot.message_handler(content_types=["new_chat_members", "left_chat_member"])
def membership(message):
    if message.content_type == "new_chat_members":
        members, kind = message.new_chat_members, "join"
    else:
        members, kind = [message.left_chat_member], "leave"
    for member in members:
        db.run(
            "INSERT INTO events (chat_id, user_id, name, kind, ts) VALUES (?, ?, ?, ?, ?)",
            message.chat.id, member.id, display_name(member), kind, time.time(),
        )


@bot.message_handler(commands=["report"])
def report(message):
    text = argument(message)
    reply = message.reply_to_message
    if reply:
        text = f"{text}\nعلى {reply.from_user.id}: {reply.text or '(وسائط)'}".strip()
    if not text:
        return send(message, "اكتب البلاغ بعد /report أو رد على الرسالة المخالفة.")
    cursor = db.run(
        "INSERT INTO reports (chat_id, user_id, text, ts) VALUES (?, ?, ?, ?)",
        message.chat.id, message.from_user.id, text[:1000], time.time(),
    )
    staff = {r["id"] for r in db.all("SELECT id FROM users WHERE is_admin = 1")} | ({OWNER_ID} - {0})
    for user_id in staff:
        try:
            bot.send_message(user_id, f"🚨 بلاغ #{cursor.lastrowid} من {message.from_user.id}:\n{text[:1000]}")
        except Exception:
            log.warning("could not notify staff member", exc_info=True)
    send(message, "✅ وصل بلاغك.")


@bot.message_handler(commands=["close"])
def close_report(message):
    arg = argument(message)
    if not is_admin(message.from_user.id) or not arg.isdigit():
        return send(message, "للمشرفين: /close رقم_البلاغ")
    db.run("UPDATE reports SET open = 0 WHERE id = ?", int(arg))
    send(message, "تم إغلاق البلاغ.")


# --- الصيانة والنسخ الاحتياطي ---
def toggle_maintenance(state=None):
    state = state or ("off" if db.setting("maintenance") == "on" else "on")
    db.set_setting("maintenance", state)
    return "🛠 وضع الصيانة: مفعّل" if state == "on" else "✅ وضع الصيانة: متوقف"


@bot.message_handler(commands=["maintenance"])
def maintenance(message):
    if not is_admin(message.from_user.id):
        return send(message, "هذا الأمر للمشرفين فقط.")
    arg = argument(message)
    send(message, toggle_maintenance(arg if arg in ("on", "off") else None))


def send_backup():
    """ينشئ نسخة ويرسلها للمالك في الخاص."""
    path = db.backup()
    if OWNER_ID:
        with path.open("rb") as file:
            bot.send_document(OWNER_ID, file, caption="💾 نسخة احتياطية")


@bot.message_handler(commands=["backup"])
def backup(message):
    if not owner_only(message):
        return
    try:
        send_backup()
        send(message, "💾 تم أخذ النسخة وإرسالها في الخاص.")
    except Exception:
        log.exception("backup failed")
        send(message, "تعذر إرسال النسخة. ابدأ محادثة خاصة مع البوت أولًا.")


# --- لوحة التحكم ---
def panel_markup():
    markup = types.InlineKeyboardMarkup(row_width=2)
    markup.add(*[types.InlineKeyboardButton(label, callback_data=f"panel:{key}") for key, label in (
        ("stats", "📊 الإحصائيات"), ("reports", "🚨 البلاغات"), ("log", "📒 السجل"),
        ("maintenance", "🛠 الصيانة"), ("backup", "💾 نسخة احتياطية"))])
    return markup


@bot.message_handler(commands=["panel"])
def panel(message):
    if not owner_only(message):
        return
    if message.chat.type != "private":
        return send(message, "افتح اللوحة في الخاص.")
    bot.send_message(message.chat.id, "🎛 لوحة المالك", reply_markup=panel_markup())


@bot.callback_query_handler(func=lambda call: call.data.startswith("panel:"))
def panel_click(call):
    if not is_owner(call.from_user.id):
        return bot.answer_callback_query(call.id, "للمالك فقط.")
    bot.answer_callback_query(call.id)
    action = call.data.split(":", 1)[1]
    if action == "backup":
        try:
            send_backup()
        except Exception:
            log.exception("backup failed")
            bot.send_message(call.message.chat.id, "تعذر إرسال النسخة.")
        return
    actions = {"stats": stats_text, "reports": reports_text, "log": log_text, "maintenance": toggle_maintenance}
    bot.send_message(call.message.chat.id, actions[action]()[:4000])

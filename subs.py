"""الاشتراكات المدفوعة بنجوم تيليغرام: الباقات، الدفع، التفعيل، التنبيهات، ولوحة المالك."""

import re
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

from telebot import types

from core import OWNER_ID, argument, bot, db, is_group, is_owner, log, send

DAY = 86400
REMIND_BEFORE = 3 * DAY
BENEFITS = "📥 50 تحميل يوميًا بدل 10\n🪄 500 رسالة ذكاء اصطناعي بدل 50"

with db.lock, db.conn:
    first_run = not db.conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'plans'").fetchone()
    db.conn.executescript("""
    CREATE TABLE IF NOT EXISTS plans (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, stars INTEGER NOT NULL, days INTEGER NOT NULL,
        active INTEGER NOT NULL DEFAULT 1
    );
    CREATE TABLE IF NOT EXISTS subs (
        user_id INTEGER PRIMARY KEY, plan TEXT NOT NULL, started_at REAL NOT NULL,
        reminded_for REAL NOT NULL DEFAULT 0, ended_for REAL NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS payments (
        charge_id TEXT PRIMARY KEY, user_id INTEGER, plan TEXT, stars INTEGER, days INTEGER,
        coupon TEXT, ts REAL, refunded INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS coupons (
        code TEXT PRIMARY KEY, percent INTEGER NOT NULL, max_uses INTEGER NOT NULL,
        used INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS user_coupons (user_id INTEGER PRIMARY KEY, code TEXT NOT NULL);
    """)
    if first_run:
        db.conn.executemany(
            "INSERT INTO plans (name, stars, days) VALUES (?, ?, ?)",
            [("شهر", 100, 30), ("3 أشهر", 250, 90), ("سنة", 900, 365)],
        )


def date(ts):
    # توقيت السعودية
    return datetime.fromtimestamp(ts, timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M")


def tell(user_id, text, **kwargs):
    try:
        bot.send_message(user_id, text, **kwargs)
        return True
    except Exception:
        log.warning("could not message a user", exc_info=True)
        return False


# --- مدة الاشتراك ---
def add_days(user_id, days, plan):
    """يضيف أيامًا (أو يخصمها إن كانت سالبة) ويعيد تاريخ النهاية."""
    with db.lock:
        now = time.time()
        end = db.user(user_id)["vip_until"]
        active = end > now
        new_end = max(end, now) + days * DAY if days > 0 else end + days * DAY
        db.set_user(user_id, "vip_until", new_end)
        if days > 0:
            db.run(
                "INSERT INTO subs (user_id, plan, started_at) VALUES (?, ?, ?) ON CONFLICT(user_id) "
                "DO UPDATE SET plan = excluded.plan, started_at = CASE WHEN ? THEN subs.started_at "
                "ELSE excluded.started_at END",
                user_id, plan, now, active,
            )
        return new_end


def cancel(user_id):
    db.set_user(user_id, "vip_until", 0)
    db.run("DELETE FROM subs WHERE user_id = ?", user_id)


def subscription_text(user_id):
    end = db.user(user_id)["vip_until"]
    if end <= time.time():
        return "باقتك: المجانية"
    row = db.one("SELECT * FROM subs WHERE user_id = ?", user_id)
    started = f"\nالبداية: {date(row['started_at'])}" if row else ""
    return f"باقتك: VIP{started}\nالنهاية: {date(end)}"


# --- الباقات والكوبونات ---
def coupon_for(user_id, code=None):
    """الكوبون المحفوظ للمستخدم إن كان ما زال صالحًا له."""
    if code is None:
        row = db.one("SELECT code FROM user_coupons WHERE user_id = ?", user_id)
        code = row["code"] if row else ""
    coupon = db.one("SELECT * FROM coupons WHERE code = ? AND used < max_uses", code)
    if not coupon or db.one(
        "SELECT 1 FROM payments WHERE user_id = ? AND coupon = ? AND refunded = 0", user_id, code
    ):
        return None
    return coupon


def price(plan, coupon):
    return max(1, plan["stars"] * (100 - coupon["percent"]) // 100) if coupon else plan["stars"]


def show_plans(chat_id, user_id):
    coupon = coupon_for(user_id)
    markup = types.InlineKeyboardMarkup()
    for plan in db.all("SELECT * FROM plans WHERE active = 1 ORDER BY days"):
        markup.add(types.InlineKeyboardButton(
            f"💎 {plan['name']} — {price(plan, coupon)} ⭐️", callback_data=f"buy:{plan['id']}", style="success"))
    note = f"\n🎟 خصم {coupon['percent']}% مطبّق." if coupon else "\nعندك كود؟ /coupon الكود"
    bot.send_message(chat_id, f"💎 باقات VIP\n\n{BENEFITS}\n\nاختر الباقة وادفع بنجوم تيليجرام ⭐️{note}", reply_markup=markup)


@bot.message_handler(commands=["subscribe"])
def subscribe(message):
    if is_group(message.chat):
        return send(message, "افتح محادثة خاصة مع البوت واكتب /subscribe")
    show_plans(message.chat.id, message.from_user.id)


@bot.callback_query_handler(func=lambda call: call.data == "menu:subscribe")
def subscribe_button(call):
    bot.answer_callback_query(call.id)
    if is_group(call.message.chat):
        return bot.send_message(call.message.chat.id, "افتح محادثة خاصة مع البوت واكتب /subscribe")
    show_plans(call.message.chat.id, call.from_user.id)


@bot.callback_query_handler(func=lambda call: call.data.startswith("buy:"))
def buy(call):
    bot.answer_callback_query(call.id)
    plan = db.one("SELECT * FROM plans WHERE id = ? AND active = 1", int(call.data[4:]))
    if not plan:
        return bot.send_message(call.message.chat.id, "هذه الباقة لم تعد متاحة.")
    coupon = coupon_for(call.from_user.id)
    amount = price(plan, coupon)
    code = coupon["code"] if coupon else ""
    bot.send_invoice(
        call.message.chat.id, title=f"VIP {plan['name']}", description=BENEFITS,
        invoice_payload=f"sub:{plan['id']}:{amount}:{code}", provider_token="", currency="XTR",
        prices=[types.LabeledPrice(f"VIP {plan['name']}", amount)],
    )


# --- الدفع ---
def parse_payload(payload):
    kind, plan_id, amount, code = payload.split(":", 3)
    if kind != "sub":
        raise ValueError(payload)
    return int(plan_id), int(amount), code


def checkout_error(query):
    """سبب رفض الدفع، أو None إذا كان سليمًا."""
    user_id = query.from_user.id
    record = db.user(user_id)
    if record["banned"]:
        return "حسابك محظور."
    if db.setting("maintenance") == "on":
        return "البوت في وضع الصيانة، جرّب لاحقًا."
    plan_id, amount, code = parse_payload(query.invoice_payload)
    plan = db.one("SELECT * FROM plans WHERE id = ? AND active = 1", plan_id)
    coupon = coupon_for(user_id, code) if code else None
    if not plan or (code and not coupon) or query.currency != "XTR" \
            or query.total_amount != amount or amount != price(plan, coupon):
        return "تغيّر السعر أو انتهى العرض. افتح /subscribe من جديد."
    return None


@bot.pre_checkout_query_handler(func=lambda query: True)
def pre_checkout(query):
    try:
        error = checkout_error(query)
    except Exception:
        log.exception("pre-checkout failed")
        error = "تعذر التحقق من الطلب. افتح /subscribe من جديد."
    bot.answer_pre_checkout_query(query.id, ok=error is None, error_message=error)


@bot.message_handler(content_types=["successful_payment"])
def paid(message):
    payment = message.successful_payment
    user_id = message.from_user.id
    plan_id, _, code = parse_payload(payment.invoice_payload)
    plan = db.one("SELECT * FROM plans WHERE id = ?", plan_id)
    charge = payment.telegram_payment_charge_id
    with db.transaction():
        # رقم العملية فريد: لا يُفعَّل الدفع نفسه مرتين
        new = db.run(
            "INSERT OR IGNORE INTO payments (charge_id, user_id, plan, stars, days, coupon, ts) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            charge, user_id, plan["name"], payment.total_amount, plan["days"], code, time.time(),
        ).rowcount
        if not new:
            return
        end = add_days(user_id, plan["days"], plan["name"])
        if code:
            db.run("UPDATE coupons SET used = used + 1 WHERE code = ?", code)
            db.run("DELETE FROM user_coupons WHERE user_id = ?", user_id)
    bot.send_message(
        message.chat.id,
        f"✅ تم الدفع وتفعيل الاشتراك\nالباقة: {plan['name']}\nالمبلغ: {payment.total_amount} ⭐️\n"
        f"{subscription_text(user_id)}\nرقم العملية: {charge}",
    )
    if OWNER_ID and OWNER_ID != user_id:
        tell(OWNER_ID, f"💰 دفع جديد: {payment.total_amount} ⭐️ من {user_id} ({plan['name']}) حتى {date(end)}")


@bot.message_handler(commands=["coupon"])
def apply_coupon(message):
    code = argument(message).upper()
    if not code:
        return send(message, "اكتب الكود بعد الأمر: /coupon CODE")
    if not coupon_for(message.from_user.id, code):
        return send(message, "الكود غير صحيح أو انتهى أو استخدمته من قبل.")
    db.run("INSERT OR REPLACE INTO user_coupons (user_id, code) VALUES (?, ?)", message.from_user.id, code)
    send(message, "✅ تم حفظ الكود.")
    if not is_group(message.chat):
        show_plans(message.chat.id, message.from_user.id)


@bot.message_handler(commands=["paysupport"])
def pay_support(message):
    text = argument(message)
    if not text:
        return send(message, "للمشاكل في الدفع أو طلب استرجاع: /paysupport اشرح المشكلة")
    db.run("INSERT INTO reports (chat_id, user_id, text, ts) VALUES (?, ?, ?, ?)",
           message.chat.id, message.from_user.id, f"[دفع] {text[:1000]}", time.time())
    if OWNER_ID:
        tell(OWNER_ID, f"💳 مشكلة دفع من {message.from_user.id}:\n{text[:1000]}")
    send(message, "✅ وصل طلبك، وسيراجعه صاحب البوت.")


# --- التنبيهات ---
def notify_expiring():
    now = time.time()
    renew = types.InlineKeyboardMarkup()
    renew.add(types.InlineKeyboardButton("🔄 تجديد", callback_data="menu:subscribe"))
    rows = db.all(
        "SELECT s.*, u.vip_until FROM subs s JOIN users u ON u.id = s.user_id "
        "WHERE u.vip_until > 0 AND u.vip_until <= ?", now + REMIND_BEFORE)
    for row in rows:
        end, user_id = row["vip_until"], row["user_id"]
        # القيمة المحفوظة هي تاريخ النهاية، فيعود التنبيه تلقائيًا بعد أي تمديد
        if end > now and row["reminded_for"] != end:
            db.run("UPDATE subs SET reminded_for = ? WHERE user_id = ?", end, user_id)
            tell(user_id, f"⏰ اشتراكك ينتهي في {date(end)}. جدّده حتى لا تنقطع المميزات.", reply_markup=renew)
        elif end <= now and row["ended_for"] != end:
            db.run("UPDATE subs SET ended_for = ? WHERE user_id = ?", end, user_id)
            tell(user_id, "انتهى اشتراك VIP ورجعت للباقة المجانية.", reply_markup=renew)


# --- لوحة المالك ---
def subscribers_text():
    rows = db.all(
        "SELECT u.id, u.name, u.vip_until, s.started_at, s.plan FROM users u LEFT JOIN subs s ON s.user_id = u.id "
        "WHERE u.vip_until > ? ORDER BY u.vip_until", time.time())
    lines = [f"{r['name']} ({r['id']}) — {r['plan'] or 'VIP'}\n"
             f"  من {date(r['started_at']) if r['started_at'] else '؟'} إلى {date(r['vip_until'])}" for r in rows]
    return (f"👥 المشتركون: {len(rows)}\n" + "\n".join(lines) +
            "\n\n/adddays رقم أيام (أو all) · /cancelsub رقم")


def revenue_text():
    total = lambda since: db.one(
        "SELECT COALESCE(SUM(stars), 0), COUNT(*) FROM payments WHERE refunded = 0 AND ts > ?", since)
    lines = ["💰 الأرباح (نجوم)"]
    for label, since in (("آخر 24 ساعة", time.time() - DAY), ("آخر 30 يوم", time.time() - 30 * DAY), ("الكل", 0)):
        stars, count = total(since)
        lines.append(f"{label}: {stars} ⭐️ ({count} عملية)")
    return "\n".join(lines)


def payments_text():
    rows = db.all("SELECT * FROM payments ORDER BY ts DESC LIMIT 10")
    lines = [f"{date(r['ts'])} — {r['user_id']} — {r['plan']} — {r['stars']} ⭐️"
             f"{' (مسترجعة)' if r['refunded'] else ''}\n{r['charge_id']}" for r in rows]
    return "🧾 آخر المدفوعات الناجحة:\n" + ("\n".join(lines) + "\n\nللاسترجاع: /refund رقم_العملية"
                                            if lines else "لا يوجد بعد.")


def plans_text():
    rows = db.all("SELECT * FROM plans WHERE active = 1 ORDER BY days")
    lines = [f"#{r['id']} {r['name']}: {r['stars']} ⭐️ / {r['days']} يوم" for r in rows]
    return ("📦 الباقات:\n" + "\n".join(lines) +
            "\n\n/addplan الاسم | النجوم | الأيام\n/setprice رقم_الباقة النجوم\n/delplan رقم_الباقة")


def coupons_text():
    rows = db.all("SELECT * FROM coupons")
    lines = [f"{r['code']}: {r['percent']}% — استُخدم {r['used']}/{r['max_uses']}" for r in rows]
    return ("🎟 الكوبونات:\n" + ("\n".join(lines) or "لا يوجد.") +
            "\n\n/newcoupon النسبة العدد\n/sendcoupon الكود رقم_العضو (أو all)\n/delcoupon الكود")


PANEL = {"subscribers": subscribers_text, "revenue": revenue_text, "payments": payments_text,
         "plans": plans_text, "coupons": coupons_text}


@bot.callback_query_handler(func=lambda call: call.data.startswith("own:"))
def panel_click(call):
    if not is_owner(call.from_user.id):
        return bot.answer_callback_query(call.id, "للمالك فقط.")
    bot.answer_callback_query(call.id)
    text = PANEL[call.data[4:]]()
    for start in range(0, len(text), 4000):
        bot.send_message(call.message.chat.id, text[start:start + 4000])


def owner_command(*names):
    """أمر للمالك فقط، في الخاص."""
    def register(function):
        def wrapper(message):
            if not is_owner(message.from_user.id):
                return send(message, "هذا الأمر للمالك فقط.")
            if is_group(message.chat):
                return send(message, "استخدم هذا الأمر في الخاص.")
            function(message, argument(message).split())
        bot.message_handler(commands=list(names))(wrapper)
        return wrapper
    return register


@owner_command("subscribers", "revenue", "payments", "plans", "coupons")
def reports(message, words):
    send(message, PANEL[re.match(r"/(\w+)", message.text).group(1)]())


@owner_command("adddays")
def adddays(message, words):
    if len(words) != 2 or not (words[0].isdigit() or words[0] == "all") \
            or not words[1].isdigit() or not 0 < int(words[1]) <= 3650:
        return send(message, "مثال: /adddays 123456 7  أو  /adddays all 3")
    days = int(words[1])
    if words[0] == "all":
        targets = [r["id"] for r in db.all("SELECT id FROM users WHERE vip_until > ?", time.time())]
    else:
        targets = [int(words[0])]
    for user_id in targets:
        end = add_days(user_id, days, "هدية")
        tell(user_id, f"🎁 أضيفت لك {days} أيام VIP. اشتراكك حتى {date(end)}")
    send(message, f"تمت إضافة {days} يوم لـ {len(targets)} مشترك.")


@owner_command("cancelsub")
def cancelsub(message, words):
    if len(words) != 1 or not words[0].isdigit():
        return send(message, "مثال: /cancelsub 123456")
    cancel(int(words[0]))
    tell(int(words[0]), "تم إلغاء اشتراك VIP. للاستفسار: /paysupport")
    send(message, "تم الإلغاء. (لا يُرجع النجوم، استخدم /refund لذلك)")


@owner_command("refund")
def refund(message, words):
    row = db.one("SELECT * FROM payments WHERE charge_id = ? AND refunded = 0", words[0] if words else "")
    if not row:
        return send(message, "اكتب رقم عملية غير مسترجعة: /refund رقم_العملية")
    try:
        bot.refund_star_payment(row["user_id"], row["charge_id"])
    except Exception:
        log.exception("refund failed")
        return send(message, "رفض تيليغرام الاسترجاع.")
    with db.lock:
        db.run("UPDATE payments SET refunded = 1 WHERE charge_id = ?", row["charge_id"])
        if db.user(row["user_id"])["vip_until"] > time.time():
            add_days(row["user_id"], -row["days"], row["plan"])
    tell(row["user_id"], f"↩️ استرجعنا لك {row['stars']} ⭐️ وخُصمت مدة الباقة.")
    send(message, "تم الاسترجاع.")


@owner_command("addplan")
def addplan(message, words):
    parts = [p.strip() for p in argument(message).split("|")]
    if len(parts) != 3 or not parts[0] or not parts[1].isdigit() or not parts[2].isdigit() \
            or not 0 < int(parts[1]) <= 10000 or not 0 < int(parts[2]) <= 3650:
        return send(message, "مثال: /addplan أسبوع | 30 | 7")
    db.run("INSERT INTO plans (name, stars, days) VALUES (?, ?, ?)", parts[0][:25], int(parts[1]), int(parts[2]))
    send(message, plans_text())


@owner_command("setprice", "delplan")
def editplan(message, words):
    deleting = message.text.startswith("/delplan")
    if len(words) != (1 if deleting else 2) or not all(w.isdigit() for w in words) \
            or (not deleting and not 0 < int(words[1]) <= 10000):
        return send(message, "مثال: /setprice 1 150  أو  /delplan 1")
    if deleting:
        db.run("UPDATE plans SET active = 0 WHERE id = ?", int(words[0]))
    else:
        db.run("UPDATE plans SET stars = ? WHERE id = ?", int(words[1]), int(words[0]))
    send(message, plans_text())


@owner_command("newcoupon")
def newcoupon(message, words):
    if len(words) != 2 or not all(w.isdigit() for w in words) or not 0 < int(words[0]) < 100 or int(words[1]) < 1:
        return send(message, "مثال: /newcoupon 20 50  (خصم 20% لخمسين شخص)")
    code = "VIP" + secrets.token_hex(3).upper()
    db.run("INSERT INTO coupons (code, percent, max_uses) VALUES (?, ?, ?)", code, int(words[0]), int(words[1]))
    send(message, f"🎟 الكود: {code}\nللإرسال: /sendcoupon {code} all")


@owner_command("delcoupon")
def delcoupon(message, words):
    deleted = db.run("DELETE FROM coupons WHERE code = ?", words[0].upper() if words else "").rowcount
    send(message, "تم حذف الكود." if deleted else "الكود غير موجود.")


def broadcast(owner_chat, user_ids, text):
    sent = 0
    for user_id in user_ids:
        sent += tell(user_id, text)
        time.sleep(0.05)  # حد الإرسال في تيليغرام
    tell(owner_chat, f"📨 وصل الكوبون إلى {sent} من {len(user_ids)}.")


@owner_command("sendcoupon")
def sendcoupon(message, words):
    coupon = db.one("SELECT * FROM coupons WHERE code = ?", words[0].upper() if words else "")
    if not coupon or len(words) != 2 or not (words[1].isdigit() or words[1] == "all"):
        return send(message, "مثال: /sendcoupon VIPABC123 all")
    if words[1] == "all":
        targets = [r["id"] for r in db.all("SELECT id FROM users WHERE banned = 0")]
    else:
        targets = [int(words[1])]
    text = f"🎟 خصم {coupon['percent']}% على VIP\nاكتب: /coupon {coupon['code']}"
    send(message, f"جاري الإرسال إلى {len(targets)}…")
    threading.Thread(target=broadcast, args=(message.chat.id, targets, text), daemon=True).start()

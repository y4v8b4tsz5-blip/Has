"""الألغاز، المسابقة اليومية، النقاط والمستويات، عجلة الحظ، التحديات."""

import hashlib
import logging
import random
import re
import threading
import time

from core import argument, bot, db, display_name, is_admin, is_group, is_group_admin, send
from db import today

log = logging.getLogger("bot")

QUESTIONS = [
    ("شيء كلما أخذت منه كبر، ما هو؟", ["الحفرة", "حفرة"]),
    ("له أسنان ولا يعض، ما هو؟", ["المشط", "مشط"]),
    ("ما الشيء الذي يكتب ولا يقرأ؟", ["القلم", "قلم"]),
    ("يمشي بلا رجلين ويبكي بلا عينين؟", ["السحاب", "الغيم", "السحابه"]),
    ("ما عاصمة اليابان؟", ["طوكيو"]),
    ("ما أكبر كوكب في المجموعة الشمسية؟", ["المشتري"]),
    ("كم عدد سور القرآن الكريم؟", ["114", "١١٤"]),
    ("ما أطول نهر في أفريقيا؟", ["النيل", "نهر النيل"]),
    ("ما عاصمة السعودية؟", ["الرياض"]),
    ("ما الحيوان الملقب بسفينة الصحراء؟", ["الجمل", "جمل", "الابل"]),
    ("كم ناتج 7 × 8 ؟", ["56", "٥٦"]),
    ("ما أسرع حيوان بري؟", ["الفهد", "فهد"]),
    ("ما الشيء الذي له رقبة وليس له رأس؟", ["الزجاجه", "القاروره", "القاروره"]),
    ("كم عدد قارات العالم؟", ["7", "٧", "سبع", "سبعه"]),
    ("ما الغاز الذي نتنفسه لنعيش؟", ["الاكسجين", "اكسجين"]),
]

LEVEL_SIZE = 100
CHALLENGE_POINTS = 15
pending = {}  # chat_id -> السؤال المفتوح
pending_lock = threading.Lock()


def normalize(text):
    text = re.sub(r"[\u064B-\u065F\u0640؟?!.،]", "", (text or "").strip().lower())
    return text.translate(str.maketrans("أإآةى", "اااهي"))


def level(points):
    return points // LEVEL_SIZE + 1


def ask(message, question, answers, points, players=None, daily=False, title="🧩 لغز"):
    with pending_lock:
        pending[message.chat.id] = {
            "answers": {normalize(a) for a in answers}, "points": points,
            "players": players, "daily": today() if daily else None,
            "expires": time.time() + 600,
        }
    bot.send_message(message.chat.id, f"{title} ({points} نقطة):\n{question}\n\nاكتب الإجابة، أو /skip.")


def check_answer(message):
    """True إذا كانت الرسالة محاولة إجابة وتم التعامل معها."""
    chat_id, user_id = message.chat.id, message.from_user.id
    with pending_lock:
        game = pending.get(chat_id)
        if not game or game["expires"] < time.time():
            pending.pop(chat_id, None)
            return False
        if game["players"] and user_id not in game["players"]:
            return False
        correct = normalize(message.text) in game["answers"]
        if correct:
            del pending[chat_id]
    if not correct:
        if is_group(message.chat):
            return False
        send(message, "❌ إجابة خاطئة، حاول مرة ثانية أو /skip.")
        return True
    if game["daily"]:
        claimed = db.run(
            "INSERT OR IGNORE INTO daily_winners (chat_id, day, user_id) VALUES (?, ?, ?)",
            chat_id, game["daily"], user_id,
        ).rowcount
        if not claimed:
            send(message, "مسابقة اليوم انتهت.")
            return True
    db.add_points(user_id, game["points"])
    total = db.user(user_id)["points"]
    send(message, f"✅ صح يا {display_name(message.from_user)}! +{game['points']} نقطة\n"
                  f"رصيدك {total} — المستوى {level(total)}")
    return True


@bot.message_handler(commands=["riddle"])
def riddle(message):
    ask(message, *random.choice(QUESTIONS), 10)


@bot.message_handler(commands=["skip"])
def skip(message):
    with pending_lock:
        game = pending.get(message.chat.id)
        # في التحدي لا يتخطاه إلا المتنافسان
        if game and game["players"] and message.from_user.id not in game["players"]:
            game = None
        elif game:
            del pending[message.chat.id]
    send(message, "تم تخطي السؤال." if game else "لا يوجد سؤال تقدر تتخطاه.")


def daily_question():
    index = int(hashlib.sha256(today().encode()).hexdigest(), 16) % len(QUESTIONS)
    return QUESTIONS[index]


@bot.message_handler(commands=["daily"])
def daily(message):
    arg = argument(message)
    chat_id = message.chat.id
    if arg in ("on", "off"):
        user_id = message.from_user.id
        if is_group(message.chat) and not (is_admin(user_id) or is_group_admin(message.chat, user_id)):
            return send(message, "هذا للمشرفين فقط.")
        sql = "INSERT OR IGNORE INTO daily_chats (chat_id) VALUES (?)" if arg == "on" else \
              "DELETE FROM daily_chats WHERE chat_id = ?"
        db.run(sql, chat_id)
        return send(message, "✅ ستصل المسابقة يوميًا 6 مساءً." if arg == "on" else "توقفت المسابقة اليومية.")
    if db.one("SELECT 1 FROM daily_winners WHERE chat_id = ? AND day = ?", chat_id, today()):
        return send(message, "مسابقة اليوم انتهت، ارجع غدًا.")
    ask(message, *daily_question(), 30, daily=True, title="🏆 مسابقة اليوم")


def post_daily():
    for row in db.all("SELECT chat_id FROM daily_chats"):
        chat_id = row["chat_id"]
        question, answers = daily_question()
        with pending_lock:
            pending[chat_id] = {
                "answers": {normalize(a) for a in answers}, "points": 30, "players": None,
                "daily": today(), "expires": time.time() + 6 * 3600,
            }
        try:
            bot.send_message(chat_id, f"🏆 مسابقة اليوم (30 نقطة):\n{question}")
        except Exception:
            log.warning("daily post failed for %s", chat_id, exc_info=True)


@bot.message_handler(commands=["challenge"])
def challenge(message):
    reply = message.reply_to_message
    if not is_group(message.chat) or not reply or reply.from_user.is_bot \
            or reply.from_user.id == message.from_user.id:
        return send(message, "في المجموعة: رد على رسالة العضو اللي تبي تتحداه بـ /challenge")
    players = {message.from_user.id, reply.from_user.id}
    title = f"⚔️ {display_name(message.from_user)} ضد {display_name(reply.from_user)}"
    ask(message, *random.choice(QUESTIONS), CHALLENGE_POINTS, players=players, title=title)


@bot.message_handler(commands=["wheel"])
def wheel(message):
    user_id = message.from_user.id
    db.user(user_id)
    spun = db.run(
        "UPDATE users SET wheel_day = ? WHERE id = ? AND wheel_day != ?", today(), user_id, today()
    ).rowcount
    if not spun:
        return send(message, "🎡 لفيت العجلة اليوم، ارجع غدًا.")
    prize = random.choices([0, 5, 10, 20, 50, 100], weights=[15, 30, 25, 18, 10, 2])[0]
    db.add_points(user_id, prize)
    send(message, f"🎡 {'حظ أوفر المرة الجاية' if not prize else f'ربحت {prize} نقطة'}!")


def points_text(user_id):
    points = db.user(user_id)["points"]
    return f"⭐️ نقاطك: {points}\nالمستوى: {level(points)}\nباقي {LEVEL_SIZE - points % LEVEL_SIZE} للمستوى التالي."


@bot.message_handler(commands=["points"])
def points(message):
    send(message, points_text(message.from_user.id))


@bot.message_handler(commands=["top"])
def top(message):
    rows = db.all("SELECT name, points FROM users WHERE points > 0 AND banned = 0 ORDER BY points DESC LIMIT 10")
    lines = [f"{i}. {r['name']} — {r['points']} (مستوى {level(r['points'])})" for i, r in enumerate(rows, 1)]
    send(message, "🏅 المتصدرون:\n" + ("\n".join(lines) or "لا أحد بعد."))

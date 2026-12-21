import requests
from telegram import Update
from telegram.ext import ApplicationBuilder, ContextTypes, CommandHandler, MessageHandler, filters

# ================== الإعدادات الأساسية ==================
TELEGRAM_BOT_TOKEN = "8003853568:AAE2Kv00TFSEL9Pfe_b7kYnLcXZYIyiOZSw"
CHAT_ID = "ضع_هنا_الـID_الخاص_بك" # هذا لضمان أن البوت يعمل معك فقط أو للتأكد
HUDSON_ROCK_API_KEY = "ضع_هنا_API_Key_من_Hudson_Rock"

SEARCH_URL = "https://api.hudsonrock.com/v5/text-search/identities"

# متغير لتخزين اسم المستخدم الذي سيرسله المستخدم
pending_username = {}

def send_to_telegram(bot, chat_id, message):
    """دالة مساعدة لإرسال الرسائل"""
    bot.send_message(chat_id=chat_id, text=message, parse_mode="HTML")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("👋 مرحباً! أنا بوت فحص حسابات روبلوكس.\n\n"
                                   "أرسل لي اسم المستخدم الذي تريد معرفة تسريباته وسأقوم بفحصه فوراً.")
    pending_username[update.effective_chat.id] = True

async def handle_username(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat_id = update.effective_chat.id
    
    # التحقق مما إذا كان المستخدم قد ضغط "بدء" سابقاً
    if not pending_username.get(chat_id):
        await update.message.reply_text("⚠️ اكتب /start أولاً لبدء العملية.")
        return

    target_user = update.message.text.strip()
    
    # حذف الحالة بعد استلام الاسم
    del pending_username[chat_id]

    await update.message.reply_text(f"🔍 جاري البحث عن تسريبات الحساب: <code>{target_user}</code> ... يرجى الانتظار.")
    
    # استدعاء دالة الفحص
    result = await check_roblox_account(target_user)
    
    if result:
        send_to_telegram(context.bot, chat_id, result)
    else:
        send_to_telegram(context.bot, chat_id, f"❌ لم يتم العثور على بيانات أو حدث خطأ أثناء الاتصال بقاعدة البيانات للحساب: {target_user}")

async def check_roblox_account(username):
    """دالة الفحص من قاعدة البيانات"""
    headers = {
        "x-api-key": HUDSON_ROCK_API_KEY,
        "Content-Type": "application/json"
    }
    
    data = {
        "identity_values": [username],
        "identity_type": "username",
        "platforms": ["roblox"]
    }

    try:
        response = requests.post(SEARCH_URL, headers=headers, json=data)
        
        if response.status_code == 200:
            result = response.json()
            
            if result.get("data"):
                breaches = result["data"]
                
                msg = f"<b>🎮 نتيجة الفحص:</b>\n\n"
                msg += f"👤 المستخدم: <code>{username}</code>\n"
                msg += f"📂 عدد التسريبات: <code>{len(breaches)}</code>\n\n"
                
                for breach in breaches:
                    breach_name = breach.get("breach_name", "غير معروف")
                    breached_date = breach.get("breached_date", "غير محدد")
                    password = breach.get("password", "لا توجد كلمة مرور مسربة")
                    
                    msg += f"🔹 <b>التسريب:</b> {breach_name}\n"
                    msg += f"📅 التاريخ: {breached_date}\n"
                    msg += f"🔑 كلمة المرور: <code>{password}</code>\n\n"
                return msg
            else:
                return f"🚫 لم يتم العثور على تسريب للحساب: @{username}"
        else:
            return f"❌ خطأ في الاتصال بقاعدة البيانات: {response.status_code}"

    except Exception as e:
        return f"❌ حدث خطأ أثناء البحث: {e}"

if __name__ == "__main__":
    app = ApplicationBuilder().token(TELEGRAM_BOT_TOKEN).build()
    
    # إضافة الأوامر
    start_handler = CommandHandler('start', start)
    message_handler = MessageHandler(filters.TEXT & (~filters.COMMAND), handle_username)
    
    app.add_handler(start_handler)
    app.add_handler(message_handler)
    
    print("🤖 البوت جاهز للعمل... أرسل له /start للبدء!")
    app.run_polling()

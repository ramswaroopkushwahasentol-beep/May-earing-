import logging
import time
import json
import threading
import asyncio
import os
import firebase_admin
from firebase_admin import credentials, db
from flask import Flask, request, jsonify
from flask_cors import CORS
from telegram import Update, ReplyKeyboardMarkup, KeyboardButton, InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

# ================== बॉट डिटेल्स (यहाँ अपनी जानकारी भरें) ==================
BOT_TOKEN = "9107814581:AAE5vgOVaav9mbZ1qjKG6Im8YsB67i8Skcs"          # <-- 1. BotFather से मिला Token डालें
BOT_USERNAME = "@Mayearinghubbot"           # <-- 2. बॉट का यूज़रनेम (@ के बिना)
SUPPORT_USERNAME = "RdxServicehub"         # <-- 3. सपोर्ट यूज़रनेम
ADMIN_ID = 6278812118                      # <-- आपकी Admin ID (पहले से सेट है)
MINI_APP_URL = "https://your-domain.com/index.html"  # <-- 4. Render URL + /index.html
# ==========================================================================

# ================== FIREBASE SETUP ==================
# Render पर Environment Variable से Key लेगा, लोकल पर फ़ाइल से
if "FIREBASE_KEY" in os.environ:
    cred = credentials.Certificate(json.loads(os.environ["FIREBASE_KEY"]))
    db_url = os.environ.get("FIREBASE_DB_URL", "https://my-earn-app-3586b-default-rtdb.firebaseio.com/")
else:
    cred = credentials.Certificate("serviceAccountKey.json")
    db_url = "https://my-earn-app-3586b-default-rtdb.firebaseio.com/"

firebase_admin.initialize_app(cred, {'databaseURL': db_url})
logging.basicConfig(level=logging.INFO)
bot_app = None

# ================== HELPER FUNCTIONS ==================
def get_user(user_id):
    return db.reference(f'users/{user_id}').get()

def create_user(user_id, username):
    db.reference(f'users/{user_id}').set({
        'user_id': user_id,
        'username': username or "NoUsername",
        'balance': 10.0,
        'invites': 0,
        'total_earning': 0.0,
        'upi_id': 'not set',
        'last_bonus_time': 0
    })

def update_user(user_id, updates):
    db.reference(f'users/{user_id}').update(updates)

def add_withdrawal(user_id, username, upi, amount):
    ref = db.reference('withdrawals')
    new_req = ref.push({
        'user_id': user_id,
        'username': username,
        'upi_id': upi,
        'amount': amount,
        'status': 'pending',
        'time': time.time()
    })
    return new_req.key

def get_withdrawal(wid):
    return db.reference(f'withdrawals/{wid}').get()

def update_withdrawal(wid, updates):
    db.reference(f'withdrawals/{wid}').update(updates)

# ================== FLASK API (Mini App के लिए) ==================
app_api = Flask(__name__)
CORS(app_api)

@app_api.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "ok"})

@app_api.route('/index.html', methods=['GET'])
def serve_mini_app():
    """Mini App का HTML इसी सर्वर से सर्व करें"""
    try:
        with open('index.html', 'r', encoding='utf-8') as f:
            return f.read(), 200, {'Content-Type': 'text/html; charset=utf-8'}
    except FileNotFoundError:
        return "index.html not found", 404

@app_api.route('/api/user/<int:user_id>', methods=['GET'])
def api_get_user(user_id):
    user = get_user(user_id)
    if not user:
        create_user(user_id, "MiniAppUser")
        user = get_user(user_id)

    all_wds = db.reference('withdrawals').get() or {}
    total_wd = sum(1 for w in all_wds.values() if w.get('user_id') == user_id)

    tasks_done = 1 if user.get('last_bonus_time', 0) > 0 else 0
    if user.get('balance', 0) > 10:
        tasks_done += 1

    return jsonify({
        "balance": round(user.get('balance', 0), 2),
        "invites": user.get('invites', 0),
        "total_earning": round(user.get('total_earning', 0), 2),
        "upi_id": user.get('upi_id', 'not set'),
        "last_bonus_time": user.get('last_bonus_time', 0),
        "total_withdrawals": total_wd,
        "tasks_completed": tasks_done,
        "bot_username": BOT_USERNAME
    })

@app_api.route('/api/update_upi', methods=['POST'])
def api_update_upi():
    data = request.json
    update_user(data['user_id'], {'upi_id': data['upi_id']})
    return jsonify({"success": True})

@app_api.route('/api/bonus', methods=['POST'])
def api_claim_bonus():
    user_id = request.json['user_id']
    user = get_user(user_id)
    if not user:
        return jsonify({"success": False, "message": "User not found"})
    now = time.time()
    last = user.get('last_bonus_time', 0)
    if now - last < 86400:
        left = 86400 - (now - last)
        return jsonify({"success": False, "message": f"Ready in {int(left//3600)}h {int((left%3600)//60)}m {int(left%60)}s"})
    new_bal = user.get('balance', 0) + 2
    update_user(user_id, {
        'balance': new_bal,
        'total_earning': user.get('total_earning', 0) + 2,
        'last_bonus_time': now
    })
    return jsonify({"success": True, "new_balance": round(new_bal, 2)})

@app_api.route('/api/ad_reward', methods=['POST'])
def api_ad_reward():
    user_id = request.json['user_id']
    user = get_user(user_id)
    if not user:
        return jsonify({"success": False, "message": "User not found"})
    new_bal = user.get('balance', 0) + 1
    update_user(user_id, {
        'balance': new_bal,
        'total_earning': user.get('total_earning', 0) + 1
    })
    return jsonify({"success": True, "new_balance": round(new_bal, 2)})

@app_api.route('/api/withdraw', methods=['POST'])
def api_withdraw():
    data = request.json
    user_id = data['user_id']
    username = data.get('username', 'NoUsername')
    user = get_user(user_id)
    if not user:
        return jsonify({"success": False, "message": "User not found"})
    if user.get('balance', 0) < 30:
        return jsonify({"success": False, "message": "Need at least ₹30"})
    if user.get('upi_id', 'not set') == 'not set':
        return jsonify({"success": False, "message": "Set UPI ID first"})

    new_bal = user['balance'] - 30
    update_user(user_id, {'balance': new_bal})
    wid = add_withdrawal(user_id, username, user['upi_id'], 30.0)

    if bot_app is not None:
        try:
            bot_loop = bot_app.bot._loop
            asyncio.run_coroutine_threadsafe(
                send_admin_withdraw_notification(wid, user_id, username, user['upi_id'], 30.0),
                bot_loop
            )
        except Exception as e:
            print("Notification error:", e)

    return jsonify({"success": True, "withdraw_id": wid})

async def send_admin_withdraw_notification(wid, user_id, username, upi, amount):
    admin_text = (
        f"🔔 नई Withdraw Request (Mini App से)!\n\n"
        f"🆔 Request ID: {wid}\n"
        f"👤 User: @{username} ({user_id})\n"
        f"📱 UPI ID: {upi}\n"
        f"💵 Amount: ₹{amount:.0f}\n\n"
        f"नीचे से Approve या Reject करें:"
    )
    admin_kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Approve", callback_data=f"approve_{wid}"),
         InlineKeyboardButton("❌ Reject", callback_data=f"reject_{wid}")]
    ])
    try:
        await bot_app.bot.send_message(chat_id=ADMIN_ID, text=admin_text, reply_markup=admin_kb)
    except Exception as e:
        print("Admin notification failed:", e)

def run_api():
    port = int(os.environ.get("PORT", 8080))
    app_api.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)

# ================== BOT MENU & HANDLERS ==================
def main_menu():
    keyboard = [
        [KeyboardButton("Bonus Zone"), KeyboardButton("My Wallet")],
        [KeyboardButton("Invite & Earn"), KeyboardButton("Withdraw")],
        [KeyboardButton("Payout Method")],
        [KeyboardButton("🚀 Open Mini App", web_app=WebAppInfo(url=MINI_APP_URL))],
        [KeyboardButton("Support")]
    ]
    return ReplyKeyboardMarkup(keyboard, resize_keyboard=True)

def format_time_left(seconds):
    return f"{int(seconds//3600)}h {int((seconds%3600)//60)}m {int(seconds%60)}s"

async def delete_bot_messages(update, context):
    chat_id = update.effective_chat.id
    for msg_id in context.user_data.get('bot_messages', []):
        try:
            await context.bot.delete_message(chat_id=chat_id, message_id=msg_id)
        except: pass
    context.user_data['bot_messages'] = []

async def send_and_store(update, context, text, reply_markup=None):
    msg = await update.message.reply_text(text, reply_markup=reply_markup)
    context.user_data.setdefault('bot_messages', []).append(msg.message_id)
    return msg

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    args = context.args
    await delete_bot_messages(update, context)

    existing = get_user(user.id)
    if not existing:
        create_user(user.id, user.username)
        if args and args[0].isdigit():
            ref_id = int(args[0])
            if ref_id != user.id:
                ref_user = get_user(ref_id)
                if ref_user:
                    update_user(ref_id, {
                        'balance': ref_user.get('balance', 0) + 5,
                        'total_earning': ref_user.get('total_earning', 0) + 5,
                        'invites': ref_user.get('invites', 0) + 1
                    })
                    try:
                        await context.bot.send_message(ref_id, "🎉 नया रेफरल! आपको ₹5 मिले।")
                    except: pass
    await update.message.reply_text("\u200b", reply_markup=main_menu())

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or "NoUsername"
    text = update.message.text
    await delete_bot_messages(update, context)

    menu_buttons = ["Bonus Zone", "My Wallet", "Invite & Earn", "Withdraw", "Payout Method", "Support", "🚀 Open Mini App"]
    if text in menu_buttons:
        context.user_data['awaiting_upi'] = False

    if context.user_data.get('awaiting_upi'):
        if "@" in text and len(text) > 4:
            update_user(user_id, {'upi_id': text})
            context.user_data['awaiting_upi'] = False
            await send_and_store(update, context, f"✅ UPI ID सेव हो गई: {text}", reply_markup=main_menu())
        else:
            await send_and_store(update, context, "❌ गलत UPI ID!")
        return

    user = get_user(user_id)
    if not user:
        create_user(user_id, username)
        user = get_user(user_id)

    balance = user.get('balance', 0)
    invites = user.get('invites', 0)
    total_earning = user.get('total_earning', 0)
    upi = user.get('upi_id', 'not set')
    last_bonus = user.get('last_bonus_time', 0)

    if text == "My Wallet":
        inline_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("Balance Statement", callback_data="balance_stmt")],
            [InlineKeyboardButton("Withdrawal History", callback_data="withdraw_hist")]
        ])
        await send_and_store(update, context, f"💰 Wallet Balance » ₹{balance:.2f}", reply_markup=inline_kb)

    elif text == "Invite & Earn":
        link = f"https://t.me/{BOT_USERNAME}?start={user_id}"
        inline_kb = InlineKeyboardMarkup([[InlineKeyboardButton("My Invites", callback_data="my_invites")]])
        await send_and_store(update, context,
            f"🎁 Free Rs.5 UPI Cash Per Invite !!\n\n🔗 Personal Link » {link}",
            reply_markup=inline_kb)

    elif text == "Withdraw":
        if balance < 30:
            left = 30 - balance
            await send_and_store(update, context,
                f"⚠️ Need At Least ₹30\n💰 Balance: ₹{balance:.0f}\nOnly ₹{left:.0f} Left = {int(left//5)+1} More Refers")
        elif upi == "not set":
            await send_and_store(update, context, "⚠️ पहले UPI सेट करें!")
        else:
            update_user(user_id, {'balance': balance - 30})
            wid = add_withdrawal(user_id, username, upi, 30.0)
            await send_and_store(update, context, f"✅ ₹30 विड्रॉल रिक्वेस्ट दर्ज!\n📱 UPI: {upi}")
            admin_kb = InlineKeyboardMarkup([
                [InlineKeyboardButton("✅ Approve", callback_data=f"approve_{wid}"),
                 InlineKeyboardButton("❌ Reject", callback_data=f"reject_{wid}")]
            ])
            try:
                await context.bot.send_message(
                    chat_id=ADMIN_ID,
                    text=f"🔔 Withdraw {wid}\n👤 @{username} ({user_id})\n📱 {upi}\n💵 ₹30",
                    reply_markup=admin_kb
                )
            except: pass

    elif text == "Payout Method":
        inline_kb = InlineKeyboardMarkup([[InlineKeyboardButton("Set UPI ID", callback_data="set_upi")]])
        await send_and_store(update, context, f"🏦 Payout Method\n📱 Current UPI: {upi}", reply_markup=inline_kb)

    elif text == "Bonus Zone":
        inline_kb = InlineKeyboardMarkup([[InlineKeyboardButton("Daily Bonus", callback_data="daily_bonus")]])
        await send_and_store(update, context, "🎁 Grab Your Free Bonus :", reply_markup=inline_kb)

    elif text == "Support":
        await send_and_store(update, context, f"💬 Support: https://t.me/{SUPPORT_USERNAME}",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("💬 Contact Support", url=f"https://t.me/{SUPPORT_USERNAME}")]
            ]))

async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data.startswith("approve_") or data.startswith("reject_"):
        if user_id != ADMIN_ID:
            await query.answer("Admin only!", show_alert=True)
            return
        wid = data.split("_", 1)[1]
        wd = get_withdrawal(wid)
        if not wd:
            await query.edit_message_text("❌ Request not found")
            return
        if wd.get('status') != 'pending':
            await query.edit_message_text("⚠️ Already processed")
            return
        req_user_id = wd['user_id']
        amount = wd['amount']
        req_upi = wd['upi_id']

        if data.startswith("approve_"):
            update_withdrawal(wid, {'status': 'approved'})
            await query.edit_message_text(f"✅ Approved {wid}\nUPI: {req_upi}\nAmount: ₹{amount}")
            try:
                await context.bot.send_message(req_user_id, f"🎉 आपका ₹{amount} का विड्रॉल Approve हो गया!\n📱 UPI: {req_upi}")
            except: pass
        else:
            update_withdrawal(wid, {'status': 'rejected'})
            req_user = get_user(req_user_id)
            if req_user:
                update_user(req_user_id, {'balance': req_user.get('balance', 0) + amount})
            await query.edit_message_text(f"❌ Rejected {wid}\nबैलेंस वापस कर दिया गया है।")
            try:
                await context.bot.send_message(req_user_id, f"❌ आपका ₹{amount} का विड्रॉल Reject कर दिया गया। बैलेंस वापस जोड़ दिया गया है।")
            except: pass
        return

    for msg_id in context.user_data.get('bot_messages', []):
        try:
            await context.bot.delete_message(chat_id=query.message.chat_id, message_id=msg_id)
        except: pass
    context.user_data['bot_messages'] = []

    user = get_user(user_id)
    balance = user.get('balance', 0)
    invites = user.get('invites', 0)
    total_earning = user.get('total_earning', 0)
    upi = user.get('upi_id', 'not set')
    last_bonus = user.get('last_bonus_time', 0)

    async def send_inline(text, reply_markup=None):
        msg = await query.message.reply_text(text, reply_markup=reply_markup)
        context.user_data.setdefault('bot_messages', []).append(msg.message_id)

    if data == "my_invites":
        await send_inline(f"👥 My Invites\nInvites: {invites}\nEarning: ₹{total_earning:.2f}")
    elif data == "balance_stmt":
        await send_inline(f"📊 Balance: ₹{balance:.2f}\nInvites: {invites}\nEarning: ₹{total_earning:.2f}")
    elif data == "withdraw_hist":
        all_wds = db.reference('withdrawals').get() or {}
        rows = [w for w in all_wds.values() if w.get('user_id') == user_id]
        rows = sorted(rows, key=lambda x: x.get('time', 0), reverse=True)[:5]
        await send_inline("📜 " + ("\n".join([f"₹{w['amount']:.0f} - {w['status'].upper()}" for w in rows]) if rows else "कोई विड्रॉल नहीं"))
    elif data == "set_upi":
        await send_inline("📱 UPI ID डालें (name@upi):")
        context.user_data['awaiting_upi'] = True
    elif data == "daily_bonus":
        now = time.time()
        if now - last_bonus < 86400:
            left = 86400 - (now - last_bonus)
            await send_inline(f"⚠️ Bonus Claimed, Come Back Later\n⏰ Ready Again In {format_time_left(left)}")
        else:
            update_user(user_id, {
                'balance': balance + 2,
                'total_earning': total_earning + 2,
                'last_bonus_time': now
            })
            await send_inline(f"🎉 ₹2 डेली बोनस मिला!\n💰 नया बैलेंस: ₹{balance+2:.2f}")

# ================== MAIN ==================
def main():
    global bot_app
    threading.Thread(target=run_api, daemon=True).start()
    bot_app = Application.builder().token(BOT_TOKEN).build()
    bot_app.add_handler(CommandHandler("start", start))
    bot_app.add_handler(CallbackQueryHandler(button_click))
    bot_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("बॉट + Firebase + Mini App API चल रहा है...")
    bot_app.run_polling()

if __name__ == "__main__":
    main()

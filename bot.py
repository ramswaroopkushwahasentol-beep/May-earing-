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

# ================== बॉट डिटेल्स ==================
BOT_TOKEN = "9107814581:AAH60TlswT1olJ9pbTtV4uuQDLGpAnFmVf0"
BOT_USERNAME = "Mayearinghubbot"
SUPPORT_USERNAME = "RdxServicehub"
ADMIN_ID = 6278812118
MINI_APP_URL = os.environ.get("MINI_APP_URL", "https://may-earing.onrender.com")
MIN_WITHDRAW = 30  # न्यूनतम विड्रॉल अमाउंट

# ================== FORCE JOIN CHANNELS ==================
CHANNELS = [
    {"link": "https://t.me/TECHHUBSTORE1", "id": -1006056819507},
    {"link": "https://t.me/hotviralbe", "id": -1002664456609},
    {"link": "https://t.me/+S8zcYhsp4zYwYjE1", "id": -1002680968306},
    {"link": "https://t.me/freemoneyearingtrck", "id": -1004326251542},
]
# ==========================================================================

# ================== FIREBASE SETUP ==================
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
        'balance': 0.0,
        'invites': 0,
        'total_earning': 0.0,
        'upi_id': 'not set',
        'last_bonus_time': 0,
        'joined': False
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

async def check_channels_joined(user_id, context):
    for ch in CHANNELS:
        try:
            member = await context.bot.get_chat_member(chat_id=ch["id"], user_id=user_id)
            if member.status not in ['member', 'administrator', 'creator']:
                return False, ch["id"]
        except Exception as e:
            print(f"Channel check error ({ch['id']}): {e}")
            return False, ch["id"]
    return True, None

def send_admin_notification_sync(wid, user_id, username, upi, amount):
    if bot_app is None:
        return
    admin_text = (
        f"🔔 नई Withdraw Request (Mini App से)!\n\n"
        f"🆔 Request ID: {wid}\n"
        f"👤 User: @{username} ({user_id})\n"
        f"📱 UPI ID: {upi}\n"
        f"💵 Amount: ₹{amount:.2f}\n\n"
        f"नीचे से Approve या Reject करें:"
    )
    admin_kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Approve", callback_data=f"approve_{wid}"),
         InlineKeyboardButton("❌ Reject", callback_data=f"reject_{wid}")]
    ])
    try:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        loop.run_until_complete(
            bot_app.bot.send_message(chat_id=ADMIN_ID, text=admin_text, reply_markup=admin_kb)
        )
        loop.close()
    except Exception as e:
        print("Admin notification failed:", e)

# ================== MINI APP HTML ==================
MINI_APP_HTML = """<!DOCTYPE html>
<html lang="hi">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
    <title>My Earning Hub</title>
    <script src="https://telegram.org/js/telegram-web-app.js"></script>
    <script src="//libtl.com/sdk.js" data-zone="12581717" data-sdk="show_12581717"></script>
    <style>
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Segoe UI', Roboto, sans-serif; }
        body { background: #0f172a; color: #fff; padding-bottom: 80px; -webkit-tap-highlight-color: transparent; }
        .header { background: linear-gradient(135deg, #1e293b, #0f172a); padding: 20px 15px; display: flex; align-items: center; gap: 12px; border-bottom: 1px solid #334155; }
        .avatar { width: 50px; height: 50px; border-radius: 50%; background: #3b82f6; display: flex; align-items: center; justify-content: center; font-size: 24px; font-weight: bold; border: 2px solid #60a5fa; overflow: hidden; }
        .avatar img { width: 100%; height: 100%; object-fit: cover; }
        .user-info h2 { font-size: 18px; margin-bottom: 2px; }
        .user-info p { font-size: 13px; color: #94a3b8; }
        .container { padding: 15px; }
        .title { font-size: 20px; font-weight: bold; margin-bottom: 15px; display: flex; align-items: center; gap: 8px; }
        .announcement { background: linear-gradient(135deg, #4c1d95, #1e3a8a); padding: 15px; border-radius: 14px; margin-bottom: 18px; border: 1px solid #3b82f6; }
        .announcement h4 { font-size: 15px; margin-bottom: 5px; }
        .announcement p { font-size: 13px; color: #cbd5e1; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 18px; }
        .stat-card { background: #1e293b; padding: 15px; border-radius: 14px; border: 1px solid #334155; box-shadow: 0 4px 6px rgba(0,0,0,0.2); }
        .stat-card .icon { font-size: 22px; margin-bottom: 8px; display: block; }
        .stat-card .val { font-size: 24px; font-weight: bold; margin-bottom: 4px; }
        .stat-card .label { font-size: 13px; color: #94a3b8; }
        .action-card { background: linear-gradient(135deg, #1e293b, #1e3a8a); padding: 18px; border-radius: 14px; margin-bottom: 15px; text-align: center; border: 1px solid #3b82f6; }
        .action-card h3 { font-size: 16px; margin-bottom: 6px; }
        .action-card p { font-size: 12px; color: #cbd5e1; margin-bottom: 14px; }
        .btn-green { background: linear-gradient(90deg, #10b981, #059669); color: #fff; border: none; width: 100%; padding: 12px; border-radius: 10px; font-size: 15px; font-weight: bold; cursor: pointer; box-shadow: 0 4px 10px rgba(16,185,129,0.3); }
        .btn-green:disabled { background: #475569; box-shadow: none; }
        .btn-purple { background: linear-gradient(90deg, #8b5cf6, #6d28d9); color: #fff; border: none; width: 100%; padding: 12px; border-radius: 10px; font-size: 15px; font-weight: bold; cursor: pointer; margin-top: 10px; }
        .input-box { width: 100%; padding: 12px; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #fff; margin-bottom: 10px; font-size: 14px; }
        .bottom-nav { position: fixed; bottom: 0; left: 0; right: 0; background: #1e293b; display: flex; justify-content: space-around; padding: 10px 0; border-top: 1px solid #334155; z-index: 100; }
        .nav-item { display: flex; flex-direction: column; align-items: center; color: #94a3b8; font-size: 12px; cursor: pointer; gap: 4px; }
        .nav-item.active { color: #38bdf8; font-weight: bold; }
        .nav-icon { font-size: 20px; }
        .page { display: none; }
        .page.active { display: block; }
        .toast { position: fixed; top: 20px; left: 50%; transform: translateX(-50%); background: #10b981; color: #fff; padding: 10px 20px; border-radius: 20px; font-size: 14px; z-index: 999; display: none; box-shadow: 0 4px 12px rgba(0,0,0,0.3); max-width: 90%; text-align: center; }
    </style>
</head>
<body>

<div class="toast" id="toast"></div>

<div class="header">
    <div class="avatar" id="avatar">👤</div>
    <div class="user-info">
        <h2 id="userName">Loading...</h2>
        <p>Telegram ID: <span id="userId">---</span></p>
    </div>
</div>

<div class="container">
    <div id="page-dashboard" class="page active">
        <div class="title">👋 User Dashboard</div>
        <div class="announcement">
            <h4>📢 Announcements</h4>
            <p id="announcementText">Welcome! Watch ads, refer friends, and withdraw easily.</p>
        </div>
        <div class="grid">
            <div class="stat-card">
                <span class="icon">💰</span>
                <div class="val" id="balanceVal">0</div>
                <div class="label">Total Coins / ₹</div>
            </div>
            <div class="stat-card">
                <span class="icon">👥</span>
                <div class="val" id="referralsVal">0</div>
                <div class="label">Total Referrals</div>
            </div>
            <div class="stat-card">
                <span class="icon">🏦</span>
                <div class="val" id="withdrawalsVal">0</div>
                <div class="label">Total Withdrawals</div>
            </div>
            <div class="stat-card">
                <span class="icon">✅</span>
                <div class="val" id="tasksVal">0</div>
                <div class="label">Tasks Completed</div>
            </div>
        </div>
        <div class="action-card">
            <h3>🎬 Watch Ad & Earn ₹0.50</h3>
            <p>Watch a short ad and get ₹0.50 instantly in your wallet!</p>
            <button class="btn-green" id="adBtn" onclick="watchAd()">▶ Watch Ad & Earn ₹0.50</button>
        </div>
        <div class="action-card">
            <h3>🎁 Daily Bonus</h3>
            <p>Claim ₹2 free bonus once every 24 hours!</p>
            <button class="btn-green" onclick="claimBonus()">Claim Daily Bonus (₹2)</button>
            <div id="bonusMsg" style="margin-top:8px; font-size:13px; color:#facc15;"></div>
        </div>
        <div class="action-card">
            <h3>🔗 Invite & Earn</h3>
            <p>Share your personal link and get ₹3 per referral!</p>
            <button class="btn-purple" onclick="shareReferral()">Share Referral Link</button>
            <p style="margin-top:10px; font-size:12px; color:#38bdf8; word-break:break-all;" id="refLinkText"></p>
        </div>
    </div>

    <div id="page-tasks" class="page">
        <div class="title">🎯 Tasks</div>
        <div class="action-card">
            <h3>🎬 Watch Ad & Earn</h3>
            <p>Har ad dekhne par ₹0.50 milega (Unlimited)</p>
            <button class="btn-green" onclick="watchAd()">▶ Watch Ad</button>
        </div>
        <div class="action-card">
            <h3>🎁 Daily Bonus Task</h3>
            <p>24 ghante mein ek baar ₹2 bonus lein</p>
            <button class="btn-green" onclick="claimBonus()">Claim ₹2 Bonus</button>
        </div>
    </div>

    <div id="page-withdraw" class="page">
        <div class="title">💸 Withdraw</div>
        <div class="action-card" style="text-align:left;">
            <h3 style="text-align:center; margin-bottom:12px;">Set UPI ID</h3>
            <input type="text" id="upiInput" class="input-box" placeholder="name@upi" />
            <button class="btn-green" onclick="saveUpi()">Save UPI ID</button>
            <p id="currentUpi" style="margin-top:10px; font-size:13px; color:#94a3b8;"></p>
        </div>
        <div class="action-card">
            <h3>💸 Withdraw Amount</h3>
            <p>Minimum withdrawal ₹30 hai. UPI set hona zaroori hai.</p>
            <input type="number" id="wdAmount" class="input-box" placeholder="Enter amount (min ₹30)" />
            <button class="btn-green" onclick="requestWithdraw()">Withdraw Now</button>
            <div id="wdMsg" style="margin-top:10px; font-size:13px; color:#facc15;"></div>
        </div>
        <div class="action-card" style="text-align:left;">
            <h3 style="text-align:center; margin-bottom:12px;">Withdrawal Status</h3>
            <div id="withdrawHistory" style="font-size:13px; color:#cbd5e1;">Loading...</div>
        </div>
    </div>

    <div id="page-profile" class="page">
        <div class="title">👤 Profile & Support</div>
        <div class="action-card" style="text-align:left;">
            <p style="margin-bottom:8px;"><b>User ID:</b> <span id="profileId"></span></p>
            <p style="margin-bottom:8px;"><b>Username:</b> <span id="profileUsername"></span></p>
            <p style="margin-bottom:8px;"><b>Total Earning:</b> ₹<span id="profileEarning">0</span></p>
            <p style="margin-bottom:8px;"><b>Total Invites:</b> <span id="profileInvites">0</span></p>
        </div>
        <div class="action-card">
            <h3>💬 Support</h3>
            <p>Kisi bhi samasya ke liye sampark karein</p>
            <button class="btn-purple" onclick="openSupport()">Contact @RdxServicehub</button>
        </div>
    </div>
</div>

<div class="bottom-nav">
    <div class="nav-item active" onclick="switchPage('dashboard', this)">
        <span class="nav-icon">🏠</span><span>Dashboard</span>
    </div>
    <div class="nav-item" onclick="switchPage('tasks', this)">
        <span class="nav-icon">🎯</span><span>Tasks</span>
    </div>
    <div class="nav-item" onclick="switchPage('withdraw', this)">
        <span class="nav-icon">💸</span><span>Withdraw</span>
    </div>
    <div class="nav-item" onclick="switchPage('profile', this)">
        <span class="nav-icon">👤</span><span>Profile</span>
    </div>
</div>

<script>
    const tg = window.Telegram.WebApp;
    tg.ready();
    tg.expand();

    const urlParams = new URLSearchParams(window.location.search);
    let userId = parseInt(urlParams.get('user_id')) || 0;
    const user = tg.initDataUnsafe.user || {};
    if (!userId && user.id) userId = user.id;
    const username = user.username || "NoUsername";

    const API_URL = "https://may-earing.onrender.com";

    document.getElementById('userId').innerText = userId;
    document.getElementById('profileId').innerText = userId;
    document.getElementById('profileUsername').innerText = "@" + username;
    document.getElementById('userName').innerText = user.first_name || "User";
    if (user.photo_url) {
        document.getElementById('avatar').innerHTML = `<img src="${user.photo_url}">`;
    }

    function showToast(msg, color = "#10b981") {
        const t = document.getElementById('toast');
        t.innerText = msg;
        t.style.background = color;
        t.style.display = 'block';
        setTimeout(() => t.style.display = 'none', 3000);
    }

    function switchPage(pageId, el) {
        document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
        document.getElementById('page-' + pageId).classList.add('active');
        document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'));
        el.classList.add('active');
        if (pageId === 'withdraw') loadWithdrawalHistory();
    }

    async function loadUser() {
        if (!userId) return;
        try {
            const res = await fetch(`${API_URL}/api/user/${userId}`);
            const data = await res.json();
            document.getElementById('balanceVal').innerText = data.balance;
            document.getElementById('referralsVal').innerText = data.invites;
            document.getElementById('withdrawalsVal').innerText = data.total_withdrawals || 0;
            document.getElementById('tasksVal').innerText = data.tasks_completed || 0;
            document.getElementById('profileEarning').innerText = data.total_earning;
            document.getElementById('profileInvites').innerText = data.invites;
            if (data.upi_id && data.upi_id !== 'not set') {
                document.getElementById('upiInput').value = data.upi_id;
                document.getElementById('currentUpi').innerText = `Current UPI: ${data.upi_id}`;
            } else {
                document.getElementById('currentUpi').innerText = `Current UPI: Not Set`;
            }
            const link = `https://t.me/${data.bot_username}?start=${userId}`;
            document.getElementById('refLinkText').innerText = link;
        } catch (e) {
            console.log("Error:", e);
        }
    }
    loadUser();
    setInterval(loadUser, 10000);

    async function loadWithdrawalHistory() {
        if (!userId) return;
        try {
            const res = await fetch(`${API_URL}/api/withdrawals/${userId}`);
            const list = await res.json();
            if (!list.length) {
                document.getElementById('withdrawHistory').innerText = "कोई विड्रॉल नहीं";
                return;
            }
            let html = "";
            list.forEach(w => {
                let color = "#facc15";
                let icon = "⏳";
                if (w.status === 'approved') { color = "#10b981"; icon = "✅"; }
                else if (w.status === 'rejected') { color = "#ef4444"; icon = "❌"; }
                html += `<div style="padding:8px 0; border-bottom:1px solid #334155;">
                    ${icon} ₹${w.amount} - <span style="color:${color}; font-weight:bold;">${w.status.toUpperCase()}</span>
                    <div style="font-size:11px; color:#94a3b8;">UPI: ${w.upi_id}</div>
                </div>`;
            });
            document.getElementById('withdrawHistory').innerHTML = html;
        } catch (e) {
            console.log(e);
        }
    }

    async function watchAd() {
        const btn = document.getElementById('adBtn');
        if (typeof show_12581717 !== 'function') {
            showToast("Ad SDK load nahi hua!", "#ef4444");
            return;
        }
        btn.disabled = true;
        btn.innerText = "Loading Ad...";
        show_12581717().then(async () => {
            await fetch(`${API_URL}/api/ad_reward`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ user_id: userId })
            });
            showToast("✅ Ad dekha! ₹0.50 mila.");
            btn.disabled = false;
            btn.innerText = "▶ Watch Ad & Earn ₹0.50";
            loadUser();
        }).catch(() => {
            showToast("❌ Ad fail hua, dobara try karein", "#ef4444");
            btn.disabled = false;
            btn.innerText = "▶ Watch Ad & Earn ₹0.50";
        });
    }

    async function claimBonus() {
        const res = await fetch(`${API_URL}/api/bonus`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ user_id: userId })
        });
        const d = await res.json();
        if (d.success) {
            showToast(`🎉 ₹2 Bonus mila! Balance: ₹${d.new_balance}`);
            document.getElementById('bonusMsg').innerText = `Bonus claimed! New balance: ₹${d.new_balance}`;
            loadUser();
        } else {
            showToast(d.message, "#ef4444");
            document.getElementById('bonusMsg').innerText = d.message;
        }
    }

    async function saveUpi() {
        const upi = document.getElementById('upiInput').value.trim();
        if (!upi.includes('@') || upi.length < 5) {
            showToast("❌ Galat UPI ID!", "#ef4444");
            return;
        }
        await fetch(`${API_URL}/api/update_upi`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ user_id: userId, upi_id: upi })
        });
        showToast("✅ UPI ID save ho gayi!");
        loadUser();
    }

    async function requestWithdraw() {
        const amount = parseFloat(document.getElementById('wdAmount').value);
        if (isNaN(amount) || amount < 30) {
            showToast("❌ Minimum ₹30 डालें!", "#ef4444");
            return;
        }
        const res = await fetch(`${API_URL}/api/withdraw`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ user_id: userId, username: username, amount: amount })
        });
        const d = await res.json();
        if (d.success) {
            showToast(`✅ Withdraw Request darj! ID: ${d.withdraw_id}`);
            document.getElementById('wdMsg').innerText = `Request pending. Admin jaldi payment karega.`;
            loadUser();
            loadWithdrawalHistory();
        } else {
            showToast(d.message, "#ef4444");
            document.getElementById('wdMsg').innerText = d.message;
        }
    }

    function shareReferral() {
        const link = `https://t.me/Mayearinghubbot?start=${userId}`;
        const text = `Join and earn ₹3 per refer! ${link}`;
        tg.openTelegramLink(`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(text)}`);
    }

    function openSupport() {
        tg.openTelegramLink("https://t.me/RdxServicehub");
    }
</script>
</body>
</html>"""

# ================== FLASK API ==================
app_api = Flask(__name__)
CORS(app_api)

@app_api.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "ok"})

@app_api.route('/')
@app_api.route('/index.html')
def serve_mini_app():
    return MINI_APP_HTML, 200, {'Content-Type': 'text/html; charset=utf-8'}

@app_api.route('/api/user/<int:user_id>', methods=['GET'])
def api_get_user(user_id):
    user = get_user(user_id)
    if not user:
        create_user(user_id, "MiniAppUser")
        user = get_user(user_id)

    all_wds = db.reference('withdrawals').get() or {}
    total_wd = sum(1 for w in all_wds.values() if w.get('user_id') == user_id)

    tasks_done = 1 if user.get('last_bonus_time', 0) > 0 else 0
    if user.get('balance', 0) > 0:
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
    new_bal = user.get('balance', 0) + 0.5
    update_user(user_id, {
        'balance': new_bal,
        'total_earning': user.get('total_earning', 0) + 0.5
    })
    return jsonify({"success": True, "new_balance": round(new_bal, 2)})

@app_api.route('/api/withdraw', methods=['POST'])
def api_withdraw():
    data = request.json
    user_id = data['user_id']
    username = data.get('username', 'NoUsername')
    amount = float(data.get('amount', 30))
    user = get_user(user_id)
    if not user:
        return jsonify({"success": False, "message": "User not found"})
    if amount < MIN_WITHDRAW:
        return jsonify({"success": False, "message": f"Minimum ₹{MIN_WITHDRAW} required"})
    if user.get('balance', 0) < amount:
        return jsonify({"success": False, "message": "Insufficient balance"})
    if user.get('upi_id', 'not set') == 'not set':
        return jsonify({"success": False, "message": "Set UPI ID first"})

    new_bal = user['balance'] - amount
    update_user(user_id, {'balance': new_bal})
    wid = add_withdrawal(user_id, username, user['upi_id'], amount)

    send_admin_notification_sync(wid, user_id, username, user['upi_id'], amount)
    return jsonify({"success": True, "withdraw_id": wid})

@app_api.route('/api/withdrawals/<int:user_id>', methods=['GET'])
def api_get_withdrawals(user_id):
    all_wds = db.reference('withdrawals').get() or {}
    rows = [w for w in all_wds.values() if w.get('user_id') == user_id]
    rows = sorted(rows, key=lambda x: x.get('time', 0), reverse=True)
    return jsonify(rows)

def run_api():
    port = int(os.environ.get("PORT", 8080))
    app_api.run(host="0.0.0.0", port=port, debug=False, use_reloader=False)

# ================== BOT MENU & HANDLERS ==================
def main_menu():
    keyboard = [
        [KeyboardButton("Bonus Zone"), KeyboardButton("My Wallet")],
        [KeyboardButton("Invite & Earn"), KeyboardButton("Withdraw")],
        [KeyboardButton("Payout Method")],
        [KeyboardButton("🚀 Open Mini App")],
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

async def send_force_join(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "🔥 Join All Telegram Channels 🔥\n"
        "💰 And Start Earning Now! 💰\n\n"
        "👋 स्वागत है!\n\n"
        "बॉट का उपयोग करने से पहले कृपया नीचे दिए गए सभी चैनल्स को Join Now बटन से जॉइन करें।\n\n"
        "जॉइन करने के बाद ✅ I Have Joined - Check पर क्लिक करें।"
    )
    keyboard = []
    for ch in CHANNELS:
        keyboard.append([InlineKeyboardButton("Join Now", url=ch['link'])])
    keyboard.append([InlineKeyboardButton("✅ I Have Joined - Check", callback_data="check_join")])
    reply_markup = InlineKeyboardMarkup(keyboard)
    msg = await update.message.reply_text(text, reply_markup=reply_markup)
    context.user_data.setdefault('bot_messages', []).append(msg.message_id)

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
                        'balance': ref_user.get('balance', 0) + 3,
                        'total_earning': ref_user.get('total_earning', 0) + 3,
                        'invites': ref_user.get('invites', 0) + 1
                    })
                    try:
                        await context.bot.send_message(ref_id, "🎉 नया रेफरल! आपको ₹3 मिले।")
                    except: pass

    if not existing or not existing.get('joined'):
        await send_force_join(update, context)
    else:
        await update.message.reply_text("स्वागत है! मेनू से विकल्प चुनें:", reply_markup=main_menu())

# ================== ADMIN COMMANDS ==================
async def add_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        user_id = int(context.args[0])
        amount = float(context.args[1])
        user = get_user(user_id)
        if not user:
            await update.message.reply_text("❌ User not found!")
            return
        new_bal = user.get('balance', 0) + amount
        update_user(user_id, {'balance': new_bal})
        await update.message.reply_text(f"✅ Added ₹{amount} to {user_id}.\nNew Balance: ₹{new_bal:.2f}")
    except:
        await update.message.reply_text("Usage: /addbalance <user_id> <amount>")

async def cut_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        user_id = int(context.args[0])
        amount = float(context.args[1])
        user = get_user(user_id)
        if not user:
            await update.message.reply_text("❌ User not found!")
            return
        new_bal = max(0, user.get('balance', 0) - amount)
        update_user(user_id, {'balance': new_bal})
        await update.message.reply_text(f"✅ Cut ₹{amount} from {user_id}.\nNew Balance: ₹{new_bal:.2f}")
    except:
        await update.message.reply_text("Usage: /cutbalance <user_id> <amount>")

async def set_balance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        user_id = int(context.args[0])
        amount = float(context.args[1])
        user = get_user(user_id)
        if not user:
            await update.message.reply_text("❌ User not found!")
            return
        update_user(user_id, {'balance': amount})
        await update.message.reply_text(f"✅ Balance set to ₹{amount:.2f} for {user_id}.")
    except:
        await update.message.reply_text("Usage: /setbalance <user_id> <amount>")

async def check_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        return
    try:
        user_id = int(context.args[0])
        user = get_user(user_id)
        if not user:
            await update.message.reply_text("❌ User not found!")
            return
        msg = (
            f"👤 User: {user.get('username')} ({user_id})\n"
            f"💰 Balance: ₹{user.get('balance', 0):.2f}\n"
            f"👥 Invites: {user.get('invites', 0)}\n"
            f"💵 Total Earning: ₹{user.get('total_earning', 0):.2f}\n"
            f"📱 UPI: {user.get('upi_id', 'not set')}\n"
            f"✅ Joined: {user.get('joined', False)}"
        )
        await update.message.reply_text(msg)
    except:
        await update.message.reply_text("Usage: /checkuser <user_id>")
# ====================================================

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or "NoUsername"
    text = update.message.text
    await delete_bot_messages(update, context)

    menu_buttons = ["Bonus Zone", "My Wallet", "Invite & Earn", "Withdraw", "Payout Method", "Support", "🚀 Open Mini App"]
    if text in menu_buttons:
        context.user_data['awaiting_upi'] = False
        context.user_data['awaiting_withdraw_amount'] = False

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

    if not user.get('joined'):
        await send_force_join(update, context)
        return

    balance = user.get('balance', 0)
    invites = user.get('invites', 0)
    total_earning = user.get('total_earning', 0)
    upi = user.get('upi_id', 'not set')
    last_bonus = user.get('last_bonus_time', 0)

    # अगर यूज़र बॉट में विड्रॉल अमाउंट डाल रहा है
    if context.user_data.get('awaiting_withdraw_amount'):
        try:
            amt = float(text)
            if amt < MIN_WITHDRAW:
                await send_and_store(update, context, f"❌ Minimum ₹{MIN_WITHDRAW} required!", reply_markup=main_menu())
            elif amt > balance:
                await send_and_store(update, context, f"❌ Insufficient balance! Aapka balance: ₹{balance:.2f}", reply_markup=main_menu())
            else:
                update_user(user_id, {'balance': balance - amt})
                wid = add_withdrawal(user_id, username, upi, amt)
                await send_and_store(update, context, f"✅ ₹{amt:.2f} का विड्रॉल रिक्वेस्ट दर्ज!\n📱 UPI: {upi}")
                admin_kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("✅ Approve", callback_data=f"approve_{wid}"),
                     InlineKeyboardButton("❌ Reject", callback_data=f"reject_{wid}")]
                ])
                try:
                    await context.bot.send_message(
                        chat_id=ADMIN_ID,
                        text=f"🔔 Withdraw {wid}\n👤 @{username} ({user_id})\n📱 {upi}\n💵 ₹{amt:.2f}",
                        reply_markup=admin_kb
                    )
                except: pass
            context.user_data['awaiting_withdraw_amount'] = False
        except:
            await send_and_store(update, context, "❌ गलत अमाउंट! सिर्फ नंबर डालें।", reply_markup=main_menu())
            context.user_data['awaiting_withdraw_amount'] = False
        return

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
            f"🎁 Free Rs.3 UPI Cash Per Invite !!\n\n🔗 Personal Link » {link}",
            reply_markup=inline_kb)

    elif text == "Withdraw":
        if balance < MIN_WITHDRAW:
            left = MIN_WITHDRAW - balance
            await send_and_store(update, context,
                f"⚠️ Need At Least ₹{MIN_WITHDRAW}\n💰 Balance: ₹{balance:.2f}\nOnly ₹{left:.2f} Left")
        elif upi == "not set":
            await send_and_store(update, context, "⚠️ पहले UPI सेट करें!")
        else:
            await send_and_store(update, context, f"💸 कितना विड्रॉल करना है? (Minimum ₹{MIN_WITHDRAW})\n\nअपना अमाउंट टाइप करें:")
            context.user_data['awaiting_withdraw_amount'] = True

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

    elif text == "🚀 Open Mini App":
        web_app_url = f"{MINI_APP_URL}?user_id={user_id}"
        inline_kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚀 Open Mini App", web_app=WebAppInfo(url=web_app_url))]
        ])
        await send_and_store(update, context, "नीचे बटन दबाकर Mini App खोलें:", reply_markup=inline_kb)

async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id
    data = query.data

    if data == "check_join":
        joined, missing_id = await check_channels_joined(user_id, context)
        if not joined:
            await query.answer("❌ आपने सभी चैनल जॉइन नहीं किए हैं! कृपया सभी चैनल जॉइन करें।", show_alert=True)
            return
        update_user(user_id, {'joined': True})
        await query.message.delete()
        await context.bot.send_message(chat_id=user_id, text="✅ स्वागत है! अब आप बॉट का उपयोग कर सकते हैं।", reply_markup=main_menu())
        return

    user = get_user(user_id)
    if not user or not user.get('joined'):
        await query.answer("⚠️ पहले सभी चैनल जॉइन करें!", show_alert=True)
        return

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
    bot_app.add_handler(CommandHandler("addbalance", add_balance))
    bot_app.add_handler(CommandHandler("cutbalance", cut_balance))
    bot_app.add_handler(CommandHandler("setbalance", set_balance))
    bot_app.add_handler(CommandHandler("checkuser", check_user))
    bot_app.add_handler(CallbackQueryHandler(button_click))
    bot_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("बॉट + Firebase + Mini App API चल रहा है...")
    bot_app.run_polling()

if __name__ == "__main__":
    main()

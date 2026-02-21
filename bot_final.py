import websocket
import json
import threading
import time
import os
import hashlib
import binascii
import secrets
import uuid
import urllib.request
from flask import Flask, jsonify, request, session, redirect
from flask_cors import CORS
from collections import deque
from datetime import datetime, timedelta, date

# ============================================================
# ⚙️  CONFIGURACIÓN GLOBAL  (mismas claves que el original)
# ============================================================
SYMBOL_GOLD          = "frxXAUUSD"
SYMBOL_EURUSD        = "frxEURUSD"
RSI_PERIOD           = 14
EMA_FAST             = 8
EMA_MID              = 21
EMA_SLOW             = 55
ATR_PERIOD           = 14
RSI_BULL             = 55
RSI_BEAR             = 45
ADMIN_PASSWORD       = "D3r!vB0t#Adm1n$2026"
PAYPAL_EMAIL         = "yainielmendez092@gmail.com"
BANK_1               = {"banco": "Banreservas", "titular": "Yainiel Zayas Méndez", "cuenta": "9604684887", "tipo": "Ahorro"}
BANK_2               = {"banco": "Qik (Banco Digital)", "titular": "Yainiel Méndez", "cuenta": "1004056457", "tipo": "Ahorro"}
PLAN_PRICES          = {"basic": 15.0, "pro": 30.0, "elite": 60.0}
NEWS_PAUSE_MINUTES   = 30
PROPOSAL_TIMEOUT_SEC = 30   # nuevo: máximo espera de respuesta de propuesta
# ============================================================

flask_app = Flask(__name__)
CORS(flask_app, supports_credentials=True)
DB_FILE      = "users_db.json"
SECRET_FILE  = "secret.key"
db_lock      = threading.Lock()  # FIX: lock para escrituras concurrentes

# ============================================================
# 🔑  SECRET KEY PERSISTENTE  (FIX: no cambia en cada reinicio)
# ============================================================
def _load_or_create_secret():
    if os.path.exists(SECRET_FILE):
        with open(SECRET_FILE, "r") as f:
            return f.read().strip()
    key = secrets.token_hex(32)
    with open(SECRET_FILE, "w") as f:
        f.write(key)
    return key

flask_app.secret_key = _load_or_create_secret()

# ============================================================
# 🔐  CONTRASEÑAS  (FIX: PBKDF2 con sal, retrocompatible con SHA-256)
# ============================================================
def hash_password(password, salt=None):
    """Genera hash PBKDF2-SHA256 con sal. Formato: '<salt_hex>:<key_hex>'"""
    if salt is None:
        salt = os.urandom(16)
    elif isinstance(salt, str):
        salt = binascii.unhexlify(salt)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)
    return binascii.hexlify(salt).decode() + ":" + binascii.hexlify(key).decode()

def verify_password(password, stored):
    """Verifica contraseña. Soporta hashes viejos SHA-256 y nuevos PBKDF2."""
    if ":" in stored:
        # Formato nuevo PBKDF2
        salt_hex = stored.split(":")[0]
        return hash_password(password, salt_hex) == stored
    else:
        # Formato viejo SHA-256 (migración automática en login)
        return hashlib.sha256(password.encode()).hexdigest() == stored

# ============================================================
# 🗄️  BASE DE DATOS JSON  (FIX: lock de escritura thread-safe)
# ============================================================
def load_db():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r") as f:
            return json.load(f)
    return {"users": {}, "payments": {}, "admin": {"password": hash_password(ADMIN_PASSWORD)}}

def save_db(db):
    with db_lock:   # FIX: escritura atómica
        with open(DB_FILE, "w") as f:
            json.dump(db, f, indent=2, default=str)

database = load_db()

def create_user(username, password, email, plan="basic"):
    if username in database["users"]:
        return False, "Usuario ya existe"
    database["users"][username] = {
        "username": username, "password": hash_password(password),
        "email": email, "plan": plan, "active": False,
        "created_at": datetime.now().isoformat(), "expires_at": None,
        # Demo Oro
        "demo_gold_token": "", "demo_gold_stake": 1.0, "demo_gold_max_loss": 10.0,
        "demo_gold_wins": 0, "demo_gold_losses": 0, "demo_gold_profit": 0.0,
        # Real Oro
        "real_gold_token": "", "real_gold_stake": 1.0, "real_gold_max_loss": 10.0,
        "real_gold_wins": 0, "real_gold_losses": 0, "real_gold_profit": 0.0,
        # Demo EURUSD
        "demo_eur_token": "", "demo_eur_stake": 1.0, "demo_eur_max_loss": 10.0,
        "demo_eur_wins": 0, "demo_eur_losses": 0, "demo_eur_profit": 0.0,
        # Real EURUSD
        "real_eur_token": "", "real_eur_stake": 1.0, "real_eur_max_loss": 10.0,
        "real_eur_wins": 0, "real_eur_losses": 0, "real_eur_profit": 0.0,
        # Activos habilitados
        "gold_enabled": True, "eur_enabled": False,
    }
    save_db(database)
    return True, "Usuario creado"

def get_user(username):
    return database["users"].get(username)

def update_user(username, data):
    if username in database["users"]:
        database["users"][username].update(data)
        save_db(database)
        return True
    return False

def create_payment(username, plan, method):
    pid = str(uuid.uuid4())[:8].upper()
    database["payments"][pid] = {
        "id": pid, "username": username, "plan": plan,
        "amount": PLAN_PRICES.get(plan, 15.0), "method": method,
        "status": "pending", "created_at": datetime.now().isoformat(),
        "approved_at": None, "notes": "",
    }
    save_db(database)
    return pid

def approve_payment(pid):
    p = database["payments"].get(pid)
    if not p: return False, "Pago no encontrado"
    if p["status"] == "approved": return False, "Ya aprobado"
    p["status"] = "approved"
    p["approved_at"] = datetime.now().isoformat()
    update_user(p["username"], {
        "active": True, "plan": p["plan"],
        "expires_at": (datetime.now() + timedelta(days=30)).isoformat(),
    })
    save_db(database)
    return True, f"Usuario {p['username']} activado 30 días"

def reject_payment(pid, notes=""):
    p = database["payments"].get(pid)
    if not p: return False, "Pago no encontrado"
    p["status"] = "rejected"
    p["notes"] = notes
    save_db(database)
    return True, "Rechazado"

# ============================================================
# 📰  NOTICIAS
# ============================================================
news_cache = {"data": [], "last_fetch": 0}

def fetch_news():
    now = time.time()
    if now - news_cache["last_fetch"] < 3600:
        return news_cache["data"]
    try:
        url = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read())
        high = [e for e in data if e.get("impact") == "High" and e.get("currency") in ("USD", "EUR", "XAU")]
        news_cache["data"] = high
        news_cache["last_fetch"] = now
        return high
    except Exception:
        return news_cache["data"]

def is_news_window():
    try:
        news = fetch_news()
        now  = datetime.utcnow()
        for e in news:
            try:
                et   = datetime.strptime(e["date"] + " " + e["time"], "%Y-%m-%d %I:%M%p")
                diff = (et - now).total_seconds() / 60
                if -5 <= diff <= NEWS_PAUSE_MINUTES:
                    return True, e.get("title", "Noticia")
            except Exception:
                continue
    except Exception:
        pass
    return False, ""

# ============================================================
# 🕐  HORARIO DE MERCADO (Hora RD = UTC-4)
# ============================================================
def is_market_open():
    now_utc = datetime.utcnow()
    rd_hour  = (now_utc.hour - 4) % 24
    weekday  = now_utc.weekday()

    if weekday == 5:                              # Sábado
        return False
    if weekday == 6:                              # Domingo
        return rd_hour >= 20
    if 18 <= rd_hour < 19:                        # Pausa diaria
        return False
    if weekday == 4 and rd_hour >= 17:            # Viernes cierre
        return False
    return True

def market_opens_at_rd():
    now_utc = datetime.utcnow()
    rd_hour  = (now_utc.hour - 4) % 24
    weekday  = now_utc.weekday()
    if weekday == 5:                 return "Domingo 8:00 PM"
    if weekday == 6 and rd_hour < 20: return "Hoy a las 8:00 PM"
    if weekday == 4 and rd_hour >= 17: return "Domingo 8:00 PM"
    if 18 <= rd_hour < 19:           return "Hoy a las 7:00 PM"
    return "Ahora mismo"

# ============================================================
# 🤖  BOT ENGINE
# ============================================================
bot_pool = {}

def get_or_create_bot(username, mode="demo", asset="gold"):
    key = f"{username}_{mode}_{asset}"
    if key not in bot_pool:
        bot_pool[key] = TradingBot(username, mode, asset)
    return bot_pool[key]


class TradingBot:
    def __init__(self, username, mode="demo", asset="gold"):
        self.username          = username
        self.mode              = mode
        self.asset             = asset
        self.symbol            = SYMBOL_GOLD if asset == "gold" else SYMBOL_EURUSD
        self.ticks             = deque(maxlen=200)
        self.real_prices       = deque(maxlen=80)
        self.running           = False
        self.contract_active   = False
        self.proposal_pending  = False
        self.proposal_sent_at  = 0.0   # FIX: para detectar timeout de propuesta
        self.authorized        = False
        self.ws                = None
        self.last_trade_time   = 0
        self.lock              = threading.Lock()

        # FIX: contador de pérdidas seguidas solo modificado bajo lock
        self._consecutive_loss = 0

        self.status = {
            "bot_state": "DETENIDO", "last_result": "—", "last_signal": "—",
            "wins": 0, "losses": 0, "profit": 0.0,
            "connection": "DESCONECTADO", "daily_loss": 0.0,
            "consecutive_loss": 0, "ticks_collected": 0,
            "last_news": "—", "market_open": False,
            "duration_used": 0, "signal_strength": 0,
            "opens_at": "—",
        }
        self._daily_loss_date = date.today()   # FIX: reset automático diario
        self._load_stats()

    # ── PROPIEDADES THREAD-SAFE ───────────────────────────────
    @property
    def consecutive_loss(self):
        with self.lock:
            return self._consecutive_loss

    @consecutive_loss.setter
    def consecutive_loss(self, value):
        with self.lock:
            self._consecutive_loss = value
        self.status["consecutive_loss"] = value

    # ── ESTADÍSTICAS ─────────────────────────────────────────
    def _prefix(self):
        return f"{self.mode}_{self.asset}"

    def _load_stats(self):
        user = get_user(self.username)
        if not user: return
        p = self._prefix()
        self.status["wins"]   = user.get(f"{p}_wins",   0)
        self.status["losses"] = user.get(f"{p}_losses", 0)
        self.status["profit"] = user.get(f"{p}_profit", 0.0)

    def _save_stats(self):
        p = self._prefix()
        update_user(self.username, {
            f"{p}_wins":   self.status["wins"],
            f"{p}_losses": self.status["losses"],
            f"{p}_profit": self.status["profit"],
        })

    def get_config(self):
        user = get_user(self.username)
        if not user: return {}
        p = self._prefix()
        return {
            "api_token": user.get(f"{p}_token", ""),
            "symbol":    self.symbol,
            "stake":     user.get(f"{p}_stake",    1.0),
            "max_loss":  user.get(f"{p}_max_loss", 10.0),
        }

    # ── RESET DIARIO AUTOMÁTICO ───────────────────────────────
    def _check_daily_reset(self):
        """FIX: resetea daily_loss automáticamente a medianoche."""
        today = date.today()
        if today != self._daily_loss_date:
            self.status["daily_loss"] = 0.0
            self._daily_loss_date = today

    # ── INDICADORES ───────────────────────────────────────────
    def calc_ema(self, prices, period):
        if len(prices) < period: return None
        k   = 2 / (period + 1)
        ema = sum(prices[:period]) / period
        for p in prices[period:]:
            ema = p * k + ema * (1 - k)
        return ema

    def calc_rsi(self, prices, period=14):
        if len(prices) < period + 1: return None
        changes  = [prices[i] - prices[i-1] for i in range(1, len(prices))]
        avg_gain = sum(max(c, 0) for c in changes[:period]) / period
        avg_loss = sum(abs(min(c, 0)) for c in changes[:period]) / period
        for ch in changes[period:]:
            avg_gain = (avg_gain * (period - 1) + max(ch, 0)) / period
            avg_loss = (avg_loss * (period - 1) + abs(min(ch, 0))) / period
        if avg_loss == 0: return 100.0
        return round(100 - (100 / (1 + avg_gain / avg_loss)), 2)

    def calc_atr(self, prices, period=14):
        if len(prices) < period + 1: return None
        trs = [abs(prices[i] - prices[i-1]) for i in range(1, len(prices))]
        return sum(trs[-period:]) / period

    def calc_momentum(self, prices, period=5):
        if len(prices) < period + 1: return None
        return prices[-1] - prices[-1 - period]

    # ── ESTRATEGIA ────────────────────────────────────────────
    def analyze(self):
        prices    = list(self.ticks)
        min_ticks = EMA_SLOW + 10

        if len(prices) < min_ticks:
            return "ESPERA", f"Recolectando... ({len(prices)}/{min_ticks})", 0, 0

        rsi      = self.calc_rsi(prices, RSI_PERIOD)
        ema_f    = self.calc_ema(prices, EMA_FAST)
        ema_m    = self.calc_ema(prices, EMA_MID)
        ema_s    = self.calc_ema(prices, EMA_SLOW)
        atr      = self.calc_atr(prices, ATR_PERIOD)
        momentum = self.calc_momentum(prices, 5)

        if any(v is None for v in [rsi, ema_f, ema_m, ema_s, atr, momentum]):
            return "ESPERA", "Indicadores insuficientes", 0, 0

        atr_pct = (atr / prices[-1]) * 100
        if atr_pct < 0.003:
            return "ESPERA", f"Mercado quieto ATR={atr_pct:.4f}%", 0, 0
        if atr_pct > 0.8:
            return "ESPERA", f"Volatilidad extrema ATR={atr_pct:.4f}%", 0, 0

        vc = vp = 0
        if ema_f > ema_m > ema_s:   vc += 1
        elif ema_f < ema_m < ema_s: vp += 1
        if rsi > RSI_BULL:   vc += 1
        elif rsi < RSI_BEAR: vp += 1
        if momentum > 0:   vc += 1
        elif momentum < 0: vp += 1
        if prices[-1] > ema_s:   vc += 1
        elif prices[-1] < ema_s: vp += 1

        detail = (f"RSI={rsi:.1f} | EMA8={ema_f:.4f} | EMA21={ema_m:.4f} | "
                  f"EMA55={ema_s:.4f} | ATR={atr_pct:.4f}% | Mom={momentum:.5f}")

        if vc == 4: return "CALL", detail, vc, 1
        if vp == 4: return "PUT",  detail, vp, 1
        if vc == 3: return "CALL", detail, vc, 2
        if vp == 3: return "PUT",  detail, vp, 2
        return "ESPERA", detail, max(vc, vp), 0

    # ── RIESGO ───────────────────────────────────────────────
    def risk_check(self):
        self._check_daily_reset()   # FIX: verificar reset diario
        cfg = self.get_config()
        if self.status["daily_loss"] >= cfg.get("max_loss", 10.0):
            self.status["bot_state"] = "⛔ LÍMITE DIARIO ALCANZADO"
            self.running = False
            return False
        if self.consecutive_loss >= 3:
            self.status["bot_state"] = "⛔ 3 PÉRDIDAS SEGUIDAS — PAUSA"
            self.running = False
            return False
        return True

    # ── WEBSOCKET ─────────────────────────────────────────────
    def send(self, data):
        try:
            if self.ws and self.ws.connected:
                self.ws.send(json.dumps(data))
        except Exception as e:
            self.status["connection"] = f"ERROR ENVÍO: {str(e)[:30]}"

    def connect_ws(self):
        cfg   = self.get_config()
        token = cfg.get("api_token", "")
        if not token:
            self.status["bot_state"] = "❌ Sin token API"
            return
        while self.running:
            try:
                self.status["connection"] = "CONECTANDO..."
                with self.lock:
                    self.authorized         = False
                    self.contract_active    = False
                    self.proposal_pending   = False
                    self.proposal_sent_at   = 0.0
                self.ws = websocket.WebSocket()
                self.ws.connect("wss://ws.derivws.com/websockets/v3?app_id=36544")
                self.status["connection"] = "CONECTADO ✅"
                self.send({"authorize": token})
                self.ws_loop()
            except Exception as e:
                self.status["connection"] = f"ERROR: {str(e)[:40]}"
                self.status["bot_state"]  = "WS CAÍDO — reconectando..."
                time.sleep(4)

    def ws_loop(self):
        cfg = self.get_config()
        while self.running:
            try:
                raw = self.ws.recv()
                msg = json.loads(raw)
            except Exception:
                break

            if msg.get("error"):
                self.status["bot_state"] = f"❌ {msg['error']['message']}"
                with self.lock:
                    self.contract_active  = False
                    self.proposal_pending = False
                    self.proposal_sent_at = 0.0
                continue

            mtype = msg.get("msg_type")

            if mtype == "authorize":
                with self.lock:
                    self.authorized = True
                self.status["bot_state"] = "AUTORIZADO ✅"
                self.send({"ticks": self.symbol, "subscribe": 1})

            elif mtype == "tick":
                price = float(msg["tick"]["quote"])
                self.ticks.append(price)
                self.real_prices.append(price)
                self.status["ticks_collected"] = len(self.ticks)

            elif mtype == "proposal":
                with self.lock:
                    if not self.proposal_pending:
                        continue
                    self.proposal_pending = False
                    self.proposal_sent_at = 0.0
                pid = msg["proposal"].get("id")
                if not pid:
                    continue
                self.status["bot_state"] = "ENVIANDO ORDEN..."
                self.send({"buy": pid, "price": cfg.get("stake", 1.0)})

            elif mtype == "buy":
                with self.lock:
                    self.contract_active = True
                    self.last_trade_time = time.time()
                cid = msg["buy"]["contract_id"]
                self.status["bot_state"] = f"⏳ ABIERTA ({self.status['duration_used']}min)"
                self.send({"proposal_open_contract": 1, "contract_id": cid, "subscribe": 1})

            elif mtype == "proposal_open_contract":
                poc = msg["proposal_open_contract"]
                if poc.get("is_sold"):
                    with self.lock:
                        self.contract_active = False
                    profit = float(poc["profit"])
                    self.status["profit"] = round(self.status["profit"] + profit, 2)
                    if profit > 0:
                        self.status["wins"]       += 1
                        self.status["last_result"] = "✅ WIN"
                        self.consecutive_loss      = 0
                    else:
                        self.status["losses"]      += 1
                        self.status["last_result"]  = "❌ LOSS"
                        self.consecutive_loss       = self.consecutive_loss + 1
                        self.status["daily_loss"]   = round(
                            self.status["daily_loss"] + abs(profit), 2)
                    self.status["bot_state"] = "ANALIZANDO..."
                    self._save_stats()

    def buy_contract(self, direction, duration_min):
        cfg = self.get_config()
        with self.lock:
            if time.time() - self.last_trade_time < 5:         return
            if self.contract_active or self.proposal_pending:   return
            if not self.authorized:                             return
            if not self.ws or not self.ws.connected:            return
            if len(self.ticks) < EMA_SLOW + 10:                return
            self.proposal_pending = True
            self.proposal_sent_at = time.time()   # FIX: marca tiempo
        self.status["duration_used"] = duration_min
        self.status["bot_state"]     = f"SOLICITANDO {direction} {duration_min}min..."
        self.send({
            "proposal": 1, "amount": cfg.get("stake", 1.0), "basis": "stake",
            "contract_type": "CALL" if direction == "CALL" else "PUT",
            "currency": "USD", "duration": duration_min, "duration_unit": "m",
            "symbol": self.symbol,
        })

    # ── LOOP PRINCIPAL ────────────────────────────────────────
    def bot_loop(self):
        while self.running:
            if not self.risk_check(): break

            # FIX: detectar propuesta trabada (timeout)
            with self.lock:
                if self.proposal_pending and self.proposal_sent_at > 0:
                    if time.time() - self.proposal_sent_at > PROPOSAL_TIMEOUT_SEC:
                        self.proposal_pending = False
                        self.proposal_sent_at = 0.0
                        self.status["bot_state"] = "⚠️ Timeout propuesta — reintentando"

            open_ = is_market_open()
            self.status["market_open"] = open_
            self.status["opens_at"]    = market_opens_at_rd()

            if not open_:
                self.status["bot_state"] = f"⏸ MERCADO CERRADO — Abre: {market_opens_at_rd()}"
                time.sleep(30)
                continue

            in_news, news_title = is_news_window()
            if in_news:
                self.status["bot_state"] = f"⚠️ PAUSA NOTICIA: {news_title[:30]}"
                self.status["last_news"] = news_title
                time.sleep(60)
                continue

            with self.lock:
                _auth = self.authorized
                _ca   = self.contract_active
                _pp   = self.proposal_pending

            if _auth and not _ca and not _pp:
                signal, detail, votes, duration = self.analyze()
                self.status["last_signal"]     = f"{signal} | {detail}"
                self.status["signal_strength"] = votes
                if signal != "ESPERA" and duration > 0:
                    self.buy_contract(signal, duration)
                else:
                    self.status["bot_state"] = f"SIN SEÑAL ({votes}/4)"

            time.sleep(1)

    # ── CONTROL ───────────────────────────────────────────────
    def start(self):
        if self.running: return False, "Ya está corriendo"
        user = get_user(self.username)
        if not user or not user.get("active"):
            return False, "Cuenta inactiva. Verifica tu pago."
        cfg = self.get_config()
        if not cfg.get("api_token"):
            return False, f"Configura token {self.mode.upper()} {self.asset.upper()} primero"
        self.running           = True
        self.consecutive_loss  = 0
        self.status["daily_loss"]  = 0.0
        self._daily_loss_date      = date.today()
        self.status["bot_state"]   = "INICIANDO..."
        threading.Thread(target=self.connect_ws, daemon=True).start()
        threading.Thread(target=self.bot_loop,   daemon=True).start()
        return True, f"Bot {self.asset.upper()} {self.mode.upper()} iniciado ✅"

    def stop(self):
        self.running = False
        self.status["bot_state"] = "DETENIDO ⛔"
        try:
            if self.ws and self.ws.connected:
                self.ws.close()
        except Exception:
            pass
        return True, "Bot detenido"

    def reset(self):
        self.consecutive_loss = 0
        self.status.update({
            "wins": 0, "losses": 0, "profit": 0.0,
            "daily_loss": 0.0, "consecutive_loss": 0,
            "last_result": "—", "last_signal": "—",
        })
        self._save_stats()


# ============================================================
# 🌐  HTML (sin cambios — mismo diseño original)
# ============================================================

LOGIN_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AURUM TRADER</title>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@300;400;600&family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>
:root{--bg:#060400;--gold:#c9a84c;--border:#3a2800;--text:#d4b896;--bright:#fff8e8}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--text);font-family:'Cormorant Garamond',serif;min-height:100vh;display:flex;align-items:center;justify-content:center}
body::before{content:'';position:fixed;inset:0;background:radial-gradient(ellipse at 50% 0%,rgba(201,168,76,0.08),transparent 70%);pointer-events:none}
.container{width:100%;max-width:420px;padding:20px;z-index:10}
.logo{text-align:center;margin-bottom:40px}
.logo-icon{font-size:48px;filter:drop-shadow(0 0 20px rgba(201,168,76,0.5))}
.logo h1{font-size:36px;font-weight:300;letter-spacing:8px;color:var(--gold);text-transform:uppercase;margin-top:10px}
.logo p{font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:4px;opacity:.4;margin-top:6px}
.card{background:rgba(15,10,0,0.97);border:1px solid var(--border);padding:36px;position:relative}
.card::before{content:'';position:absolute;top:0;left:20%;right:20%;height:1px;background:linear-gradient(90deg,transparent,var(--gold),transparent)}
.tabs{display:flex;margin-bottom:28px;border-bottom:1px solid var(--border)}
.tab{flex:1;padding:10px;text-align:center;cursor:pointer;font-family:'Share Tech Mono',monospace;font-size:12px;letter-spacing:3px;text-transform:uppercase;opacity:.4;transition:all .3s}
.tab.active{opacity:1;color:var(--gold);border-bottom:2px solid var(--gold);margin-bottom:-1px}
.fg{margin-bottom:16px}
.fg label{display:block;font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:3px;opacity:.5;margin-bottom:6px;text-transform:uppercase}
.fg input,.fg select{width:100%;background:#080500;border:1px solid var(--border);color:var(--bright);font-family:'Share Tech Mono',monospace;font-size:13px;padding:9px 12px;outline:none;transition:border-color .3s}
.fg input:focus,.fg select:focus{border-color:var(--gold)}
.fg select option{background:#080500}
.btn-g{width:100%;padding:13px;background:linear-gradient(135deg,#7a5c1a,#c9a84c,#7a5c1a);color:#000;font-family:'Share Tech Mono',monospace;font-size:12px;letter-spacing:4px;text-transform:uppercase;border:none;cursor:pointer;font-weight:700;margin-top:8px;transition:all .3s}
.btn-g:hover{box-shadow:0 0 30px rgba(201,168,76,.4)}
.msg{padding:10px;margin-top:14px;font-family:'Share Tech Mono',monospace;font-size:12px;border-left:2px solid var(--gold);background:rgba(201,168,76,.05);display:none}
.plan-row{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin:8px 0 16px}
.pc{border:1px solid var(--border);padding:10px 6px;text-align:center;cursor:pointer;transition:all .3s}
.pc.sel{border-color:var(--gold);background:rgba(201,168,76,.08)}
.pc .pn{font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:2px;text-transform:uppercase;opacity:.6}
.pc .pp{font-size:18px;color:var(--gold);margin-top:4px;font-weight:600}
.pay-info{background:rgba(201,168,76,.05);border:1px solid var(--border);padding:14px;margin-top:14px;font-size:13px;line-height:1.9;display:none}
#regForm{display:none}
</style>
</head>
<body>
<div class="container">
  <div class="logo">
    <div class="logo-icon">⚜️</div>
    <h1>Aurum</h1>
    <p>// MULTI-ASSET TRADING SYSTEM</p>
  </div>
  <div class="card">
    <div class="tabs">
      <div class="tab active" onclick="showTab('login')">ACCEDER</div>
      <div class="tab" onclick="showTab('register')">REGISTRARSE</div>
    </div>
    <div id="loginForm">
      <div class="fg"><label>Usuario</label><input type="text" id="lu" placeholder="tu usuario"></div>
      <div class="fg"><label>Contraseña</label><input type="password" id="lp" placeholder="••••••••"></div>
      <button class="btn-g" onclick="doLogin()">ENTRAR AL PANEL</button>
      <div class="msg" id="lm"></div>
    </div>
    <div id="regForm">
      <div class="fg"><label>Usuario</label><input type="text" id="ru" placeholder="elige un usuario"></div>
      <div class="fg"><label>Email</label><input type="email" id="re" placeholder="tu@email.com"></div>
      <div class="fg"><label>Contraseña</label><input type="password" id="rp" placeholder="mínimo 6 caracteres"></div>
      <label style="font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:3px;opacity:.5;text-transform:uppercase">Plan</label>
      <div class="plan-row">
        <div class="pc sel" onclick="selPlan('basic',this)"><div class="pn">Basic</div><div class="pp">$15</div></div>
        <div class="pc" onclick="selPlan('pro',this)"><div class="pn">Pro</div><div class="pp">$30</div></div>
        <div class="pc" onclick="selPlan('elite',this)"><div class="pn">Elite</div><div class="pp">$60</div></div>
      </div>
      <div class="fg"><label>Método de pago</label>
        <select id="rm">
          <option value="paypal">PayPal</option>
          <option value="banreservas">Banreservas</option>
          <option value="qik">Qik (Banco Digital)</option>
        </select>
      </div>
      <button class="btn-g" onclick="doReg()">CREAR CUENTA</button>
      <div class="pay-info" id="pi"></div>
      <div class="msg" id="rm2"></div>
    </div>
  </div>
</div>
<script>
let plan='basic';
function showTab(t){
  document.getElementById('loginForm').style.display=t==='login'?'block':'none';
  document.getElementById('regForm').style.display=t==='register'?'block':'none';
  document.querySelectorAll('.tab').forEach((e,i)=>e.classList.toggle('active',(t==='login'&&i===0)||(t==='register'&&i===1)));
}
function selPlan(p,el){plan=p;document.querySelectorAll('.pc').forEach(c=>c.classList.remove('sel'));el.classList.add('sel');}
async function doLogin(){
  const u=document.getElementById('lu').value.trim(),p=document.getElementById('lp').value,m=document.getElementById('lm');
  if(!u||!p){showMsg(m,'Completa todos los campos');return;}
  const r=await fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,password:p})});
  const d=await r.json();
  if(d.success)window.location.href='/dashboard';else showMsg(m,d.msg);
}
async function doReg(){
  const u=document.getElementById('ru').value.trim(),e=document.getElementById('re').value.trim(),p=document.getElementById('rp').value;
  const me=document.getElementById('rm').value,m=document.getElementById('rm2'),pi=document.getElementById('pi');
  if(!u||!e||!p){showMsg(m,'Completa todos los campos');return;}
  const r=await fetch('/api/register',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,email:e,password:p,plan,method:me})});
  const d=await r.json();
  if(d.success){pi.innerHTML=d.payment_instructions;pi.style.display='block';showMsg(m,'');}
  else showMsg(m,d.msg);
}
function showMsg(el,t){el.textContent=t;el.style.display=t?'block':'none';}
</script>
</body></html>"""

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AURUM TRADER — Panel</title>
<link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@300;400;600&family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>
:root{--bg:#060400;--sur:#0d0900;--bor:#2a1e00;--gold:#c9a84c;--g2:#f0d080;--g3:#7a5c1a;--grn:#4cff8c;--red:#ff4c6a;--dim:#2a1e00;--txt:#c4a876;--br:#fff8e8;--mut:#6a5030}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--txt);font-family:'Cormorant Garamond',serif;min-height:100vh;overflow-x:hidden}
body::before{content:'';position:fixed;inset:0;background:radial-gradient(ellipse at 50% -20%,rgba(201,168,76,0.06),transparent 60%);pointer-events:none;z-index:0}
header{position:relative;z-index:10;display:flex;align-items:center;justify-content:space-between;padding:14px 24px;border-bottom:1px solid var(--bor);background:linear-gradient(90deg,#060400,#0f0800 50%,#060400)}
.logo{display:flex;align-items:center;gap:12px}
.logo-sym{font-size:26px;filter:drop-shadow(0 0 12px rgba(201,168,76,.6))}
.logo h1{font-size:22px;font-weight:300;letter-spacing:6px;color:var(--gold);text-transform:uppercase}
.logo p{font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:3px;opacity:.35;margin-top:2px}
.hdr-r{display:flex;align-items:center;gap:16px}
.mbadge{display:flex;align-items:center;gap:7px;padding:5px 12px;border:1px solid var(--bor);font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:2px}
.mdot{width:7px;height:7px;border-radius:50%;background:#444;transition:background .4s}
.mdot.open{background:var(--grn);box-shadow:0 0 8px var(--grn);animation:pulse 2s infinite}
.mdot.closed{background:var(--red)}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}
.clk{font-family:'Share Tech Mono',monospace;font-size:13px;color:var(--gold);opacity:.6}
.lbtn{font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:2px;padding:5px 10px;border:1px solid var(--dim);color:var(--mut);background:transparent;cursor:pointer;transition:all .3s}
.lbtn:hover{border-color:var(--red);color:var(--red)}
main{position:relative;z-index:10;max-width:1400px;margin:0 auto;padding:20px 20px 60px;display:grid;grid-template-columns:260px 1fr;gap:16px}
.panel{background:var(--sur);border:1px solid var(--bor);position:relative;overflow:hidden}
.panel::before{content:'';position:absolute;top:0;left:0;right:0;height:1px;background:linear-gradient(90deg,transparent,var(--gold),transparent);opacity:.35}
.pt{font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:3px;color:var(--gold);opacity:.5;padding:11px 14px 9px;text-transform:uppercase;border-bottom:1px solid var(--bor)}
.sidebar{grid-column:1;grid-row:1/6;display:flex;flex-direction:column;gap:14px}
.asset-switch{padding:14px 16px}
.sw-label{font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:3px;opacity:.5;text-transform:uppercase;margin-bottom:10px}
.sw-row{display:flex;align-items:center;justify-content:space-between;padding:8px 0;border-bottom:1px solid var(--bor)}
.sw-row:last-child{border-bottom:none}
.sw-name{font-family:'Share Tech Mono',monospace;font-size:12px;color:var(--br)}
.sw-sub{font-family:'Share Tech Mono',monospace;font-size:9px;opacity:.4;margin-top:2px}
.toggle{position:relative;width:44px;height:22px;cursor:pointer}
.toggle input{opacity:0;width:0;height:0}
.slider{position:absolute;inset:0;background:var(--dim);border-radius:22px;transition:.3s}
.slider::before{content:'';position:absolute;height:16px;width:16px;left:3px;bottom:3px;background:#666;border-radius:50%;transition:.3s}
input:checked+.slider{background:var(--g3)}
input:checked+.slider::before{transform:translateX(22px);background:var(--gold)}
.mtabs{display:grid;grid-template-columns:1fr 1fr;border-bottom:1px solid var(--bor)}
.mtab{padding:11px;text-align:center;cursor:pointer;font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:2px;text-transform:uppercase;opacity:.4;transition:all .3s;border-bottom:2px solid transparent}
.mtab.active.demo{opacity:1;color:var(--gold);border-bottom-color:var(--gold)}
.mtab.active.real{opacity:1;color:var(--grn);border-bottom-color:var(--grn)}
.ctrls{padding:14px}
.btn{display:block;width:100%;padding:11px;border:none;font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:3px;cursor:pointer;transition:all .3s;text-transform:uppercase;margin-bottom:7px}
.btn:last-child{margin-bottom:0}
.btn-demo{background:linear-gradient(135deg,#3a2800,#6a4c0a);color:var(--gold);border:1px solid var(--g3)}
.btn-demo:hover{box-shadow:0 0 20px rgba(201,168,76,.3)}
.btn-real{background:linear-gradient(135deg,#003a1a,#005c28);color:var(--grn);border:1px solid #004020}
.btn-real:hover{box-shadow:0 0 20px rgba(76,255,140,.2)}
.btn-stop{background:linear-gradient(135deg,#3a0010,#5c001e);color:var(--red);border:1px solid #400015}
.btn-rst{background:transparent;color:var(--mut);border:1px solid var(--dim);font-size:10px}
.btn-rst:hover{border-color:var(--gold);color:var(--gold)}
.cfg{padding:12px 14px}
.fl{margin-bottom:10px}
.fl label{display:block;font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:3px;color:var(--gold);opacity:.5;margin-bottom:5px;text-transform:uppercase}
.fl input{width:100%;background:#080600;border:1px solid var(--bor);color:var(--br);font-family:'Share Tech Mono',monospace;font-size:12px;padding:7px 9px;outline:none;transition:border-color .3s}
.fl input:focus{border-color:var(--gold)}
.svbtn{display:block;width:100%;padding:8px;background:transparent;border:1px solid var(--dim);color:var(--gold);font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:3px;cursor:pointer;transition:all .3s;text-transform:uppercase}
.svbtn:hover{background:rgba(201,168,76,.07);border-color:var(--gold)}
.rsk{padding:12px 14px}
.rl{display:flex;justify-content:space-between;font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:1px;margin-bottom:5px;text-transform:uppercase;opacity:.6}
.rb{height:4px;background:var(--dim);overflow:hidden;margin-bottom:10px}
.rf{height:100%;background:linear-gradient(90deg,var(--grn),#c9a84c,var(--red));width:0%;transition:width .6s}
.content{grid-column:2;grid-row:1}
.kpi-row{display:grid;grid-template-columns:repeat(5,1fr);gap:10px;margin-bottom:14px}
.kpi{background:var(--sur);border:1px solid var(--bor);padding:14px 10px;text-align:center;position:relative;overflow:hidden}
.kpi::after{content:'';position:absolute;bottom:0;left:0;right:0;height:1px}
.kpi.p::after{background:var(--grn)}.kpi.n::after{background:var(--red)}.kpi.g::after{background:var(--gold)}
.kl{font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:3px;opacity:.4;text-transform:uppercase;margin-bottom:7px}
.kv{font-family:'Share Tech Mono',monospace;font-size:20px;font-weight:700}
.kv.p{color:var(--grn)}.kv.n{color:var(--red)}.kv.g{color:var(--gold)}
.mid-row{grid-column:2;grid-row:2;display:grid;grid-template-columns:1fr 300px;gap:14px}
.chart-wrap{padding:12px 14px;height:200px}
canvas{width:100%!important;height:100%!important}
.stbox{padding:14px}
.sbadge{padding:9px 14px;font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:2px;border:1px solid var(--bor);background:rgba(201,168,76,.03);color:var(--gold);text-align:center;margin-bottom:12px;word-break:break-word;transition:all .4s}
.ir{display:flex;justify-content:space-between;align-items:center;padding:7px 0;border-bottom:1px solid rgba(42,30,0,.8);font-size:12px}
.ir:last-child{border-bottom:none}
.ik{font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:2px;opacity:.4;text-transform:uppercase}
.iv{font-family:'Share Tech Mono',monospace;color:var(--br);font-size:11px}
.bot-row{grid-column:2;grid-row:3;display:grid;grid-template-columns:1fr 1fr;gap:14px}
.sig-content{padding:14px;text-align:center}
.sig-main{font-family:'Share Tech Mono',monospace;font-size:40px;letter-spacing:8px;padding:14px 0;transition:all .4s}
.sig-main.CALL{color:var(--grn);text-shadow:0 0 30px rgba(76,255,140,.5)}
.sig-main.PUT{color:var(--red);text-shadow:0 0 30px rgba(255,76,106,.5)}
.sig-main.ESPERA{color:var(--dim)}
.str-bar{display:flex;gap:5px;justify-content:center;margin-bottom:12px}
.sd{width:22px;height:5px;background:var(--dim);transition:background .4s}
.sd.on{background:var(--gold);box-shadow:0 0 8px rgba(201,168,76,.6)}
.dur-b{display:block;width:fit-content;margin:0 auto 10px;padding:3px 12px;font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:2px;border:1px solid var(--g3);color:var(--gold)}
.sig-det{font-family:'Share Tech Mono',monospace;font-size:9px;opacity:.4;padding:0 6px 10px;line-height:1.9;word-break:break-all}
.ind-row{display:grid;grid-template-columns:repeat(4,1fr);gap:6px}
.ib{background:#080600;border:1px solid var(--bor);padding:7px 3px;text-align:center}
.in{font-family:'Share Tech Mono',monospace;font-size:8px;letter-spacing:2px;opacity:.35;text-transform:uppercase}
.iv2{font-family:'Share Tech Mono',monospace;font-size:12px;color:var(--br);margin-top:3px}
.log-content{padding:10px 14px}
#logList{list-style:none;height:200px;overflow-y:auto;display:flex;flex-direction:column-reverse}
#logList::-webkit-scrollbar{width:3px}
#logList::-webkit-scrollbar-thumb{background:var(--dim)}
#logList li{font-family:'Share Tech Mono',monospace;font-size:10px;padding:4px 0;border-bottom:1px solid rgba(42,30,0,.5);display:flex;gap:7px}
#logList li .ts{color:var(--gold);opacity:.4;flex-shrink:0}
#logList li .msg{color:var(--txt)}
#logList li.win .msg{color:var(--grn)}
#logList li.loss .msg{color:var(--red)}
#logList li.info .msg{color:var(--gold)}
#logList li.warn .msg{color:#ff9933}
.asset-tabs{display:flex;gap:8px;margin-bottom:14px}
.atab{padding:6px 16px;font-family:'Share Tech Mono',monospace;font-size:10px;letter-spacing:2px;border:1px solid var(--bor);color:var(--mut);background:transparent;cursor:pointer;transition:all .3s;text-transform:uppercase}
.atab.active{border-color:var(--gold);color:var(--gold);background:rgba(201,168,76,.07)}
.atab.eur.active{border-color:#4c8cff;color:#4c8cff;background:rgba(76,140,255,.07)}
@media(max-width:1000px){main{grid-template-columns:1fr}.sidebar{grid-column:1;grid-row:auto}.mid-row,.bot-row{grid-template-columns:1fr}.kpi-row{grid-template-columns:repeat(3,1fr)}.content,.mid-row,.bot-row{grid-column:1}}
</style>
</head>
<body>
<header>
  <div class="logo">
    <div class="logo-sym">⚜️</div>
    <div><h1>Aurum Trader</h1><p>// MULTI-ASSET GOLD + EURUSD</p></div>
  </div>
  <div class="hdr-r">
    <div class="mbadge"><div class="mdot" id="mdot"></div><span id="mktTxt">VERIFICANDO</span></div>
    <div class="clk" id="clk">--:--:--</div>
    <button class="lbtn" onclick="logout()">SALIR</button>
  </div>
</header>
<main>
  <aside class="sidebar">
    <div class="panel">
      <div class="pt">// activos habilitados</div>
      <div class="asset-switch">
        <div class="sw-row">
          <div><div class="sw-name">⚜️ Oro (XAU/USD)</div><div class="sw-sub">Siempre disponible</div></div>
          <label class="toggle"><input type="checkbox" id="goldSwitch" checked onchange="toggleAsset('gold',this.checked)"><span class="slider"></span></label>
        </div>
        <div class="sw-row">
          <div><div class="sw-name">💱 EUR/USD</div><div class="sw-sub">Forex L-V</div></div>
          <label class="toggle"><input type="checkbox" id="eurSwitch" onchange="toggleAsset('eur',this.checked)"><span class="slider"></span></label>
        </div>
      </div>
    </div>
    <div class="panel">
      <div class="mtabs">
        <div class="mtab active demo" id="tabDemo" onclick="setMode('demo')">🧪 DEMO</div>
        <div class="mtab real" id="tabReal" onclick="setMode('real')">💰 REAL</div>
      </div>
      <div class="ctrls">
        <button class="btn btn-demo" onclick="startBot('demo')">▶ INICIAR DEMO</button>
        <button class="btn btn-real" onclick="startBot('real')">💰 ACTIVAR REAL</button>
        <button class="btn btn-stop" onclick="stopBot()">■ DETENER</button>
        <button class="btn btn-rst" onclick="resetStats()">↺ REINICIAR STATS</button>
      </div>
    </div>
    <div class="panel">
      <div class="pt">// token demo</div>
      <div class="cfg">
        <div class="fl"><label>🧪 Token Demo (VRTC)</label><input type="password" id="demoToken" placeholder="Pega token demo..."></div>
        <div class="fl"><label>Stake Demo USD</label><input type="number" id="demoStake" value="1" min="0.35" step="0.35"></div>
        <div class="fl"><label>Max Pérdida Demo</label><input type="number" id="demoMaxLoss" value="10"></div>
        <button class="svbtn" onclick="saveConfig('demo')">GUARDAR DEMO</button>
      </div>
    </div>
    <div class="panel">
      <div class="pt">// token real</div>
      <div class="cfg">
        <div class="fl"><label>💰 Token Real (CR)</label><input type="password" id="realToken" placeholder="Pega token real..."></div>
        <div class="fl"><label>Stake Real USD</label><input type="number" id="realStake" value="1" min="0.35" step="0.35"></div>
        <div class="fl"><label>Max Pérdida Real</label><input type="number" id="realMaxLoss" value="10"></div>
        <button class="svbtn" onclick="saveConfig('real')">GUARDAR REAL</button>
      </div>
    </div>
    <div class="panel">
      <div class="pt">// gestión de riesgo</div>
      <div class="rsk">
        <div class="rl"><span>Pérdida diaria</span><span id="rlv">$0.00</span></div>
        <div class="rb"><div class="rf" id="rFill"></div></div>
        <div class="rl"><span>Pérd. seguidas</span><span id="rCon">0/3</span></div>
        <div class="rb"><div class="rf" id="cFill"></div></div>
      </div>
    </div>
  </aside>
  <div class="content">
    <div class="asset-tabs">
      <button class="atab active" id="atabGold" onclick="setAsset('gold')">⚜️ ORO</button>
      <button class="atab eur" id="atabEur" onclick="setAsset('eur')">💱 EUR/USD</button>
    </div>
    <div class="kpi-row">
      <div class="kpi p"><div class="kl">Profit</div><div class="kv p" id="kP">$0.00</div></div>
      <div class="kpi p"><div class="kl">Victorias</div><div class="kv p" id="kW">0</div></div>
      <div class="kpi n"><div class="kl">Pérdidas</div><div class="kv n" id="kL">0</div></div>
      <div class="kpi g"><div class="kl">Win Rate</div><div class="kv g" id="kWR">—%</div></div>
      <div class="kpi g"><div class="kl">Total</div><div class="kv g" id="kT">0</div></div>
    </div>
  </div>
  <div class="mid-row">
    <div class="panel">
      <div class="pt">// precio tiempo real — <span id="chartLabel">XAU/USD</span></div>
      <div class="chart-wrap"><canvas id="priceChart"></canvas></div>
    </div>
    <div class="panel">
      <div class="pt">// estado del sistema</div>
      <div class="stbox">
        <div class="sbadge" id="botState">DETENIDO</div>
        <div class="ir"><span class="ik">Resultado</span><span class="iv" id="lastRes">—</span></div>
        <div class="ir"><span class="ik">Ticks</span><span class="iv" id="tCol">0</span></div>
        <div class="ir"><span class="ik">Mercado</span><span class="iv" id="mktStat">—</span></div>
        <div class="ir"><span class="ik">Duración usada</span><span class="iv" id="durUsed">—</span></div>
        <div class="ir"><span class="ik">Abre</span><span class="iv" id="opensAt">—</span></div>
        <div class="ir"><span class="ik">Modo</span><span class="iv" id="modeAct">DEMO / ORO</span></div>
      </div>
    </div>
  </div>
  <div class="bot-row">
    <div class="panel">
      <div class="pt">// señal de entrada</div>
      <div class="sig-content">
        <div class="sig-main ESPERA" id="sigMain">ESPERA</div>
        <div class="str-bar">
          <div class="sd" id="sd1"></div><div class="sd" id="sd2"></div>
          <div class="sd" id="sd3"></div><div class="sd" id="sd4"></div>
        </div>
        <div class="dur-b" id="durB">— min</div>
        <div class="sig-det" id="sigDet">Sin datos...</div>
        <div class="ind-row">
          <div class="ib"><div class="in">RSI</div><div class="iv2" id="iRsi">—</div></div>
          <div class="ib"><div class="in">EMA8</div><div class="iv2" id="iE8">—</div></div>
          <div class="ib"><div class="in">EMA21</div><div class="iv2" id="iE21">—</div></div>
          <div class="ib"><div class="in">EMA55</div><div class="iv2" id="iE55">—</div></div>
        </div>
      </div>
    </div>
    <div class="panel">
      <div class="pt">// registro de actividad</div>
      <div class="log-content"><ul id="logList"></ul></div>
    </div>
  </div>
</main>
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>
<script>
let mode='demo', asset='gold', prevS={};
const logs=[];
const chartData={labels:[],datasets:[{data:[],borderColor:'#c9a84c',borderWidth:1.5,pointRadius:0,fill:true,tension:0.35,
  backgroundColor:(ctx)=>{const g=ctx.chart.ctx.createLinearGradient(0,0,0,ctx.chart.height);g.addColorStop(0,'rgba(201,168,76,0.18)');g.addColorStop(1,'rgba(201,168,76,0)');return g;}}]};
const chart=new Chart(document.getElementById('priceChart'),{type:'line',data:chartData,
  options:{responsive:true,maintainAspectRatio:false,animation:{duration:0},plugins:{legend:{display:false}},
    scales:{x:{display:false},y:{grid:{color:'rgba(42,30,0,0.8)',drawBorder:false},ticks:{color:'rgba(196,168,118,0.4)',font:{family:'Share Tech Mono',size:9},maxTicksLimit:5}}}}});
function updateClock(){document.getElementById('clk').textContent=new Date().toTimeString().slice(0,8);}
setInterval(updateClock,1000);updateClock();
function addLog(msg,type=''){
  const ts=new Date().toTimeString().slice(0,8);
  logs.unshift({ts,msg,type});if(logs.length>100)logs.pop();
  document.getElementById('logList').innerHTML=logs.map(l=>`<li class="${l.type}"><span class="ts">${l.ts}</span><span class="msg">${l.msg}</span></li>`).join('');
}
addLog('Aurum Trader iniciado ⚜️','info');
function setMode(m){
  mode=m;
  document.getElementById('tabDemo').className='mtab'+(m==='demo'?' active demo':'');
  document.getElementById('tabReal').className='mtab'+(m==='real'?' active real':'');
  addLog('Modo: '+m.toUpperCase(),'info');fetchStatus();
}
function setAsset(a){
  asset=a;
  document.getElementById('atabGold').className='atab'+(a==='gold'?' active':'');
  document.getElementById('atabEur').className='atab eur'+(a==='eur'?' active':'');
  document.getElementById('chartLabel').textContent=a==='gold'?'XAU/USD':'EUR/USD';
  chartData.datasets[0].borderColor=a==='gold'?'#c9a84c':'#4c8cff';
  addLog('Activo: '+(a==='gold'?'ORO XAU/USD':'EUR/USD'),'info');fetchStatus();
}
async function toggleAsset(a,enabled){
  await fetch('/api/bot/toggle_asset',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({asset:a,enabled})});
  addLog((a==='gold'?'⚜️ Oro':'💱 EUR/USD')+': '+(enabled?'HABILITADO ✅':'DESHABILITADO ⛔'),'info');
}
async function fetchStatus(){
  try{
    const r=await fetch(`/api/bot/status?mode=${mode}&asset=${asset}`,{signal:AbortSignal.timeout(3000)});
    const d=await r.json();
    if(d.success)updateUI(d.data);
    document.getElementById('mdot').className='mdot '+(d.data?.market_open?'open':'closed');
    document.getElementById('mktTxt').textContent=d.data?.market_open?'MERCADO ABIERTO':'MERCADO CERRADO';
  }catch(e){}
}
function updateUI(d){
  if(!d)return;
  const profit=parseFloat(d.profit)||0;
  const el=document.getElementById('kP');el.textContent='$'+profit.toFixed(2);el.className='kv '+(profit>=0?'p':'n');
  document.getElementById('kW').textContent=d.wins??0;
  document.getElementById('kL').textContent=d.losses??0;
  document.getElementById('kWR').textContent=d.winrate??'—%';
  document.getElementById('kT').textContent=d.total_trades??0;
  document.getElementById('botState').textContent=d.bot_state??'—';
  const lr=document.getElementById('lastRes');lr.textContent=d.last_result??'—';
  lr.style.color=(d.last_result||'').includes('WIN')?'var(--grn)':(d.last_result||'').includes('LOSS')?'var(--red)':'';
  document.getElementById('tCol').textContent=d.ticks_collected??0;
  document.getElementById('mktStat').textContent=d.market_open?'✅ Abierto':'⛔ Cerrado';
  document.getElementById('durUsed').textContent=d.duration_used?(d.duration_used+' min'):'—';
  document.getElementById('opensAt').textContent=d.opens_at??'—';
  document.getElementById('modeAct').textContent=mode.toUpperCase()+' / '+(asset==='gold'?'ORO':'EUR/USD');
  const mxL=parseFloat(document.getElementById('demoMaxLoss').value)||10;
  document.getElementById('rFill').style.width=Math.min(100,((d.daily_loss||0)/mxL)*100)+'%';
  document.getElementById('cFill').style.width=Math.min(100,((d.consecutive_loss||0)/3)*100)+'%';
  document.getElementById('rlv').textContent='$'+(d.daily_loss||0).toFixed(2);
  document.getElementById('rCon').textContent=(d.consecutive_loss||0)+'/3';
  const raw=(d.last_signal||'ESPERA | Sin datos').split('|');
  const sig=raw[0].trim(),det=raw.slice(1).join('|').trim();
  const sm=document.getElementById('sigMain');sm.textContent=sig;sm.className='sig-main '+sig;
  document.getElementById('sigDet').textContent=det;
  const v=d.signal_strength||0;
  for(let i=1;i<=4;i++)document.getElementById('sd'+i).className='sd'+(i<=v?' on':'');
  document.getElementById('durB').textContent=d.duration_used?(d.duration_used+' min'):'Calculando...';
  const rM=det.match(/RSI=([\d.]+)/),e8M=det.match(/EMA8=([\d.]+)/),e21M=det.match(/EMA21=([\d.]+)/),e55M=det.match(/EMA55=([\d.]+)/);
  if(rM)document.getElementById('iRsi').textContent=parseFloat(rM[1]).toFixed(1);
  if(e8M)document.getElementById('iE8').textContent=parseFloat(e8M[1]).toFixed(4);
  if(e21M)document.getElementById('iE21').textContent=parseFloat(e21M[1]).toFixed(4);
  if(e55M)document.getElementById('iE55').textContent=parseFloat(e55M[1]).toFixed(4);
  if(d.real_prices&&d.real_prices.length>0){
    const prices=d.real_prices;
    if(prices.length!==chartData.datasets[0].data.length){
      chartData.labels=prices.map((_,i)=>i);chartData.datasets[0].data=[...prices];chart.update('none');
    } else if(prices.at(-1)!==chartData.datasets[0].data.at(-1)){
      chartData.labels.push(chartData.labels.length);chartData.datasets[0].data.push(prices.at(-1));
      if(chartData.labels.length>80){chartData.labels.shift();chartData.datasets[0].data.shift();}
      chart.update('none');
    }
  }
  if(d.last_result!==prevS.last_result&&d.last_result&&d.last_result!=='—')
    addLog(`[${mode.toUpperCase()}/${asset.toUpperCase()}] ${d.last_result} $${profit.toFixed(2)}`,d.last_result.includes('WIN')?'win':'loss');
  if(d.bot_state!==prevS.bot_state&&d.bot_state)addLog('Estado: '+d.bot_state,'info');
  prevS={...d};
}
async function startBot(m){
  if(m==='real'&&!confirm('⚠️ Operarás con DINERO REAL en '+(asset==='gold'?'Oro':'EUR/USD')+'. ¿Confirmas?'))return;
  const r=await fetch(`/api/bot/start?mode=${m}&asset=${asset}`);
  const d=await r.json();addLog(d.msg,d.success?'info':'loss');
}
async function stopBot(){const r=await fetch(`/api/bot/stop?mode=${mode}&asset=${asset}`);const d=await r.json();addLog(d.msg,'warn');}
async function resetStats(){await fetch(`/api/bot/reset?mode=${mode}&asset=${asset}`);addLog('Stats reiniciadas ↺','info');}
async function saveConfig(m){
  const token=document.getElementById(m+'Token').value.trim();
  const stake=document.getElementById(m+'Stake').value;
  const maxL=document.getElementById(m+'MaxLoss').value;
  if(!token){addLog('⚠️ Token '+m+' requerido','loss');return;}
  const r=await fetch('/api/bot/config',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({mode:m,asset,token,stake:parseFloat(stake),max_loss:parseFloat(maxL)})});
  const d=await r.json();
  document.getElementById(m+'Token').value='';
  document.getElementById(m+'Token').placeholder='✅ Token '+m+' guardado';
  addLog(d.msg,'info');
}
async function logout(){await fetch('/api/logout');window.location.href='/';}
fetchStatus();setInterval(fetchStatus,2000);
</script>
</body></html>"""

ADMIN_HTML = """<!DOCTYPE html>
<html><head><meta charset="UTF-8"><title>Admin Aurum</title>
<link href="https://fonts.googleapis.com/css2?family=Share+Tech+Mono&display=swap" rel="stylesheet">
<style>
:root{--bg:#060400;--gold:#c9a84c;--grn:#4cff8c;--red:#ff4c6a;--sur:#0d0900;--bor:#2a1e00;--txt:#c4a876}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--txt);font-family:'Share Tech Mono',monospace;padding:24px}
h1{color:var(--gold);letter-spacing:4px;margin-bottom:24px;font-size:18px}
h2{color:var(--gold);letter-spacing:3px;margin:24px 0 12px;font-size:12px;opacity:.6}
table{width:100%;border-collapse:collapse;margin-bottom:24px;font-size:11px}
th{padding:9px 10px;border-bottom:1px solid var(--bor);text-align:left;opacity:.4;letter-spacing:2px;text-transform:uppercase}
td{padding:9px 10px;border-bottom:1px solid rgba(42,30,0,.5)}
.badge{display:inline-block;padding:2px 8px;font-size:9px;letter-spacing:2px}
.badge.active{color:var(--grn);border:1px solid var(--grn)}
.badge.inactive{color:var(--red);border:1px solid var(--red)}
.badge.pending{color:var(--gold);border:1px solid var(--gold)}
.badge.approved{color:var(--grn);border:1px solid var(--grn)}
.badge.rejected{color:var(--red);border:1px solid var(--red)}
.bs{padding:3px 8px;font-family:'Share Tech Mono',monospace;font-size:9px;letter-spacing:1px;border:none;cursor:pointer;margin-right:4px}
.ba{background:#004020;color:var(--grn);border:1px solid var(--grn)}
.br{background:#3a0010;color:var(--red);border:1px solid var(--red)}
.bt{background:#3a2800;color:var(--gold);border:1px solid var(--gold)}
.lo{float:right;padding:7px 14px;background:transparent;border:1px solid var(--bor);color:var(--txt);font-family:'Share Tech Mono',monospace;cursor:pointer;font-size:10px;letter-spacing:2px}
.lo:hover{border-color:var(--red);color:var(--red)}
</style></head>
<body>
<button class="lo" onclick="fetch('/api/logout').then(()=>location.href='/')">SALIR</button>
<h1>⚜️ AURUM — PANEL ADMIN</h1>
<h2>// PAGOS PENDIENTES</h2>
<table id="pt"><thead><tr><th>ID</th><th>Usuario</th><th>Plan</th><th>Monto</th><th>Método</th><th>Fecha</th><th>Estado</th><th>Acciones</th></tr></thead><tbody></tbody></table>
<h2>// USUARIOS</h2>
<table id="ut"><thead><tr><th>Usuario</th><th>Plan</th><th>Estado</th><th>Bot</th><th>Profit</th><th>Expira</th><th>Acciones</th></tr></thead><tbody></tbody></table>
<script>
async function load(){
  const[pr,ur]=await Promise.all([fetch('/api/admin/payments').then(r=>r.json()),fetch('/api/admin/users').then(r=>r.json())]);
  if(pr.success)document.querySelector('#pt tbody').innerHTML=pr.payments.map(p=>`<tr><td>${p.id}</td><td>${p.username}</td><td>${p.plan}</td><td>$${p.amount}</td><td>${p.method}</td><td>${(p.created_at||'').slice(0,16)}</td><td><span class="badge ${p.status}">${p.status.toUpperCase()}</span></td><td>${p.status==='pending'?`<button class="bs ba" onclick="appr('${p.id}')">APROBAR</button><button class="bs br" onclick="rej('${p.id}')">RECHAZAR</button>`:'—'}</td></tr>`).join('');
  if(ur.success)document.querySelector('#ut tbody').innerHTML=ur.users.map(u=>`<tr><td>${u.username}</td><td>${u.plan}</td><td><span class="badge ${u.active?'active':'inactive'}">${u.active?'ACTIVO':'INACTIVO'}</span></td><td>${u.bot_running?'🟢':'⚫'}</td><td style="color:${(u.profit||0)>=0?'#4cff8c':'#ff4c6a'}">$${(u.profit||0).toFixed(2)}</td><td>${(u.expires_at||'—').slice(0,10)}</td><td><button class="bs bt" onclick="tog('${u.username}',${!u.active})">${u.active?'DESACTIVAR':'ACTIVAR'}</button></td></tr>`).join('');
}
async function appr(id){if(!confirm('¿Aprobar '+id+'?'))return;await fetch('/api/admin/payment/approve',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({payment_id:id})});load();}
async function rej(id){const n=prompt('Motivo:','');await fetch('/api/admin/payment/reject',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({payment_id:id,notes:n||''})});load();}
async function tog(u,a){await fetch('/api/admin/user/toggle',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:u,active:a})});load();}
load();setInterval(load,10000);
</script></body></html>"""


# ============================================================
# 🌐  FLASK RUTAS  (FIX: redirect() importado correctamente)
# ============================================================

@flask_app.route("/")
def home():
    if session.get("username"):
        return redirect("/dashboard")           # FIX: era flask_app.redirect()
    return LOGIN_HTML, 200, {"Content-Type": "text/html"}

@flask_app.route("/dashboard")
def dashboard():
    if not session.get("username"):
        return redirect("/")                    # FIX: era flask_app.redirect()
    return DASHBOARD_HTML, 200, {"Content-Type": "text/html"}

@flask_app.route("/admin")
def admin():
    if not session.get("is_admin"):
        return redirect("/admin/login")         # FIX: era flask_app.redirect()
    return ADMIN_HTML, 200, {"Content-Type": "text/html"}

@flask_app.route("/admin/login")
def admin_login_page():
    return """<!DOCTYPE html><html><head><meta charset="UTF-8"><title>Admin</title>
    <link href="https://fonts.googleapis.com/css2?family=Share+Tech+Mono&display=swap" rel="stylesheet">
    <style>*{box-sizing:border-box;margin:0;padding:0}body{background:#060400;display:flex;align-items:center;justify-content:center;min-height:100vh;font-family:'Share Tech Mono',monospace}
    .box{background:#0d0900;border:1px solid #2a1e00;padding:36px;width:300px}
    h2{color:#c9a84c;letter-spacing:4px;margin-bottom:24px;font-size:14px}
    input{width:100%;background:#080600;border:1px solid #2a1e00;color:#fff8e8;font-family:'Share Tech Mono',monospace;font-size:13px;padding:9px;outline:none;margin-bottom:12px}
    button{width:100%;padding:11px;background:linear-gradient(135deg,#3a2800,#c9a84c);color:#000;font-family:'Share Tech Mono',monospace;font-size:11px;letter-spacing:3px;border:none;cursor:pointer;font-weight:700}
    </style></head><body><div class="box"><h2>⚜️ ADMIN ACCESS</h2>
    <input type="password" id="p" placeholder="Contraseña admin">
    <button onclick="login()">ENTRAR</button></div>
    <script>async function login(){const r=await fetch('/api/admin/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({password:document.getElementById('p').value})});const d=await r.json();if(d.success)window.location.href='/admin';else alert('Contraseña incorrecta');}</script>
    </body></html>""", 200, {"Content-Type": "text/html"}

# ── AUTH ─────────────────────────────────────────────────────
@flask_app.route("/api/register", methods=["POST"])
def api_register():
    data = request.get_json()
    if not data: return jsonify({"success": False, "msg": "Sin datos"})
    username = data.get("username", "").strip().lower()
    password = data.get("password", "")
    email    = data.get("email", "").strip()
    plan     = data.get("plan", "basic")
    method   = data.get("method", "paypal")
    if not username or not password or not email:
        return jsonify({"success": False, "msg": "Completa todos los campos"})
    if len(password) < 6:
        return jsonify({"success": False, "msg": "Contraseña mínimo 6 caracteres"})
    ok, msg = create_user(username, password, email, plan)
    if not ok: return jsonify({"success": False, "msg": msg})
    pid    = create_payment(username, plan, method)
    amount = PLAN_PRICES.get(plan, 15.0)
    if method == "paypal":
        instr = f"✅ Cuenta creada. Envía <b>${amount}</b> por PayPal a: <b>{PAYPAL_EMAIL}</b><br>Concepto: <b>{pid}</b><br>Acceso activo en menos de 24h."
    elif method == "banreservas":
        instr = f"✅ Cuenta creada. Transfiere <b>${amount}</b> a:<br>Banco: <b>{BANK_1['banco']}</b><br>Titular: <b>{BANK_1['titular']}</b><br>Cuenta Ahorro: <b>{BANK_1['cuenta']}</b><br>Concepto: <b>{pid}</b>"
    else:
        instr = f"✅ Cuenta creada. Transfiere <b>${amount}</b> a:<br>Banco: <b>{BANK_2['banco']}</b><br>Titular: <b>{BANK_2['titular']}</b><br>Cuenta Ahorro: <b>{BANK_2['cuenta']}</b><br>Concepto: <b>{pid}</b>"
    session["username"] = username
    return jsonify({"success": True, "payment_instructions": instr, "payment_id": pid})

@flask_app.route("/api/login", methods=["POST"])
def api_login():
    data = request.get_json()
    if not data: return jsonify({"success": False, "msg": "Sin datos"})
    username = data.get("username", "").strip().lower()
    password = data.get("password", "")
    user     = get_user(username)
    if not user: return jsonify({"success": False, "msg": "Usuario no encontrado"})
    if not verify_password(password, user["password"]):
        return jsonify({"success": False, "msg": "Contraseña incorrecta"})
    # FIX: migrar hash viejo SHA-256 a PBKDF2 en el primer login
    if ":" not in user["password"]:
        update_user(username, {"password": hash_password(password)})
    session["username"] = username
    return jsonify({"success": True, "redirect": "/dashboard"})

@flask_app.route("/api/admin/login", methods=["POST"])
def api_admin_login():
    data = request.get_json()
    if data and verify_password(data.get("password", ""), database["admin"]["password"]):
        session["is_admin"] = True
        return jsonify({"success": True})
    return jsonify({"success": False})

@flask_app.route("/api/logout")
def api_logout():
    session.clear()
    return jsonify({"success": True})

# ── BOT ──────────────────────────────────────────────────────
@flask_app.route("/api/bot/status")
def api_bot_status():
    username = session.get("username")
    if not username: return jsonify({"success": False}), 401
    mode  = request.args.get("mode", "demo")
    asset = request.args.get("asset", "gold")
    bot   = get_or_create_bot(username, mode, asset)
    user  = get_user(username)
    s     = bot.status
    total = s["wins"] + s["losses"]
    wr    = round((s["wins"] / total * 100), 1) if total > 0 else 0
    return jsonify({
        "success": True,
        "user_info": {"active": user.get("active"), "plan": user.get("plan"), "expires_at": user.get("expires_at")},
        "data": {**s, "winrate": f"{wr}%", "total_trades": total,
                 "real_prices": list(bot.real_prices), "bot_running": bot.running,
                 "gold_enabled": user.get("gold_enabled", True),
                 "eur_enabled":  user.get("eur_enabled",  False)}
    })

@flask_app.route("/api/bot/start")
def api_bot_start():
    username = session.get("username")
    if not username: return jsonify({"success": False, "msg": "No autenticado"}), 401
    mode  = request.args.get("mode", "demo")
    asset = request.args.get("asset", "gold")
    user  = get_user(username)
    if asset == "eur" and not user.get("eur_enabled", False):
        return jsonify({"success": False, "msg": "EUR/USD no está habilitado. Actívalo primero."})
    ok, msg = get_or_create_bot(username, mode, asset).start()
    return jsonify({"success": ok, "msg": msg})

@flask_app.route("/api/bot/stop")
def api_bot_stop():
    username = session.get("username")
    if not username: return jsonify({"success": False}), 401
    mode  = request.args.get("mode", "demo")
    asset = request.args.get("asset", "gold")
    ok, msg = get_or_create_bot(username, mode, asset).stop()
    return jsonify({"success": ok, "msg": msg})

@flask_app.route("/api/bot/reset")
def api_bot_reset():
    username = session.get("username")
    if not username: return jsonify({"success": False}), 401
    mode  = request.args.get("mode", "demo")
    asset = request.args.get("asset", "gold")
    get_or_create_bot(username, mode, asset).reset()
    return jsonify({"success": True})

@flask_app.route("/api/bot/config", methods=["POST"])
def api_bot_config():
    username = session.get("username")
    if not username: return jsonify({"success": False}), 401
    data  = request.get_json()
    mode  = data.get("mode", "demo")
    asset = data.get("asset", "gold")
    p     = f"{mode}_{asset}"
    updates = {}
    if data.get("token"):    updates[f"{p}_token"]    = data["token"].strip()
    if data.get("stake"):    updates[f"{p}_stake"]    = float(data["stake"])
    if data.get("max_loss"): updates[f"{p}_max_loss"] = float(data["max_loss"])
    update_user(username, updates)
    bot = bot_pool.get(f"{username}_{mode}_{asset}")
    if bot and bot.running and data.get("token"):
        bot.stop()
        time.sleep(1)
        bot.start()
    return jsonify({"success": True, "msg": f"✅ Config {mode.upper()} {asset.upper()} guardada"})

@flask_app.route("/api/bot/toggle_asset", methods=["POST"])
def api_toggle_asset():
    username = session.get("username")
    if not username: return jsonify({"success": False}), 401
    data    = request.get_json()
    asset   = data.get("asset", "gold")
    enabled = data.get("enabled", True)
    update_user(username, {f"{asset}_enabled": enabled})
    if not enabled:
        for m in ["demo", "real"]:
            bot = bot_pool.get(f"{username}_{m}_{asset}")
            if bot and bot.running:
                bot.stop()
    return jsonify({"success": True})

# ── ADMIN ─────────────────────────────────────────────────────
@flask_app.route("/api/admin/payments")
def api_admin_payments():
    if not session.get("is_admin"): return jsonify({"success": False}), 403
    payments = sorted(database["payments"].values(), key=lambda p: p["created_at"], reverse=True)
    return jsonify({"success": True, "payments": payments})

@flask_app.route("/api/admin/users")
def api_admin_users():
    if not session.get("is_admin"): return jsonify({"success": False}), 403
    users = []
    for uname, user in database["users"].items():
        running = any(b.running for k, b in bot_pool.items() if k.startswith(uname))
        profit  = sum(b.status.get("profit", 0) for k, b in bot_pool.items() if k.startswith(uname))
        users.append({"username": uname, "email": user.get("email", ""),
                      "plan": user.get("plan", "basic"), "active": user.get("active", False),
                      "expires_at": user.get("expires_at"), "bot_running": running, "profit": profit})
    return jsonify({"success": True, "users": users})

@flask_app.route("/api/admin/payment/approve", methods=["POST"])
def api_approve():
    if not session.get("is_admin"): return jsonify({"success": False}), 403
    data = request.get_json()
    ok, msg = approve_payment(data.get("payment_id"))
    return jsonify({"success": ok, "msg": msg})

@flask_app.route("/api/admin/payment/reject", methods=["POST"])
def api_reject():
    if not session.get("is_admin"): return jsonify({"success": False}), 403
    data = request.get_json()
    ok, msg = reject_payment(data.get("payment_id"), data.get("notes", ""))
    return jsonify({"success": ok, "msg": msg})

@flask_app.route("/api/admin/user/toggle", methods=["POST"])
def api_toggle():
    if not session.get("is_admin"): return jsonify({"success": False}), 403
    data     = request.get_json()
    username = data.get("username")
    active   = data.get("active", True)
    if not active:
        for k, b in list(bot_pool.items()):
            if k.startswith(username) and b.running:
                b.stop()
    update_user(username, {"active": active})
    return jsonify({"success": True})

# ============================================================
# 🚀  ARRANQUE
# ============================================================
if __name__ == "__main__":
    print("=" * 60)
    print("  ⚜️  AURUM TRADER — ORO + EUR/USD")
    print(f"  Panel:        http://localhost:5001")
    print(f"  Admin:        http://localhost:5001/admin")
    print(f"  Admin pass:   {ADMIN_PASSWORD}")
    print(f"  Mercado RD:   L-V (Dom 8PM - Vie 5PM)")
    print(f"  Pausa diaria: 6:00 PM - 7:00 PM RD")
    print("=" * 60)
    flask_app.run(host="0.0.0.0", port=5001, debug=False)

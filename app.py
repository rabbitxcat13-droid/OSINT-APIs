import os
import json
import re
import sqlite3
import secrets
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template
import httpx
import cloudscraper
import time
import threading

app = Flask(__name__)

# ============================================================
# YOUR BRANDING
# ============================================================
YOUR_OWNER          = "@z3shann"
YOUR_POWERED_BY     = "⏤͟͟͞͞^᪲᪲Ꮓᴇᴇ፝֟ѕнαии ♡—"
YOUR_POWERED_BY_URL = "https://t.me/zeshannn"
YOUR_JOIN_TAG       = "@zeshannn"

# ============================================================
# ENV & ADMIN CONFIG
# ============================================================
TARGET_NUM2INFO = os.environ.get("TARGET_NUM2INFO")
TARGET_TG2NUM   = os.environ.get("TARGET_TG2NUM")
ADMIN_PASSWORD  = os.environ.get("ADMIN_PASSWORD", "admin123")

# ============================================================
# DATABASE SETUP (SQLite with WAL & busy_timeout)
# ============================================================
DB_LOCK = threading.Lock()

def get_db_connection():
    # timeout=15.0: 15 seconds wait if database is locked
    # isolation_level=None: autocommit mode, we handle transactions explicitly
    conn = sqlite3.connect('api_keys.db', timeout=15.0, check_same_thread=False, isolation_level=None)
    # WAL mode: allows concurrent reads and writes
    conn.execute("PRAGMA journal_mode=WAL")
    # busy_timeout: 15 seconds wait (in milliseconds)
    conn.execute("PRAGMA busy_timeout=15000")
    return conn

def init_db():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS keys
                 (key TEXT PRIMARY KEY, label TEXT, api_type TEXT, expires_at TEXT, call_limit INTEGER, calls_used INTEGER, status TEXT DEFAULT 'active')''')
    try:
        c.execute("ALTER TABLE keys ADD COLUMN status TEXT DEFAULT 'active'")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    conn.close()

init_db()

def is_key_valid(key, requested_api):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT expires_at, call_limit, calls_used, api_type, status FROM keys WHERE key=?", (key,))
    row = c.fetchone()
    if not row:
        conn.close()
        return False, "Invalid API Key", None

    expires_at = datetime.fromisoformat(row[0])
    call_limit, calls_used, api_type = row[1], row[2], row[3]
    status = row[4] if row[4] else 'active'

    if status == 'disabled':
        conn.close()
        return False, "API Key is disabled by Admin", None
    if datetime.now() > expires_at:
        conn.close()
        return False, "expired", {"expires_at": expires_at.strftime("%Y-%m-%d %H:%M:%S")}
    if calls_used >= call_limit:
        conn.close()
        return False, "Call Limit Exceeded", None
    if api_type != "both" and api_type != requested_api:
        conn.close()
        return False, f"This key is not valid for {requested_api}", None

    # Update usage count
    c.execute("UPDATE keys SET calls_used = calls_used + 1 WHERE key=?", (key,))
    conn.commit()
    c.execute("SELECT calls_used FROM keys WHERE key=?", (key,))
    new_calls_used = c.fetchone()[0]
    conn.close()

    key_details = {
        "Key": key,
        "used": new_calls_used,
        "limit": call_limit,
        "remaining": call_limit - new_calls_used,
        "expires": expires_at.strftime("%Y-%m-%d %H:%M:%S")
    }
    return True, "Valid", key_details

# ============================================================
# ROUTES
# ============================================================
@app.route('/', methods=['GET'])
def landing():
    return render_template('index.html', owner=YOUR_OWNER, powered_by=YOUR_POWERED_BY,
                           powered_by_url=YOUR_POWERED_BY_URL)

@app.route('/health', methods=['GET', 'HEAD'])
def health_check():
    return "", 200

@app.route('/api/generate', methods=['POST'])
def generate_key():
    try:
        data = request.json
        if data.get('admin_password') != ADMIN_PASSWORD:
            return jsonify({"success": False, "error": "Unauthorized"}), 401
        label = data.get('label', 'My Key')
        api_type = data.get('api_type', 'both')
        days = int(data.get('days', 30))
        limit = int(data.get('limit', 1000))
        custom_key = data.get('custom_key', '').strip()
        new_key = custom_key if custom_key else "osint_" + secrets.token_hex(16)
        expires_at = (datetime.now() + timedelta(days=days)).isoformat()

        conn = get_db_connection()
        c = conn.cursor()
        c.execute("INSERT INTO keys (key, label, api_type, expires_at, call_limit, calls_used, status) VALUES (?, ?, ?, ?, ?, 0, 'active')",
                  (new_key, label, api_type, expires_at, limit))
        conn.commit()
        conn.close()
        return jsonify({"success": True, "api_key": new_key, "label": label, "api_type": api_type})
    except sqlite3.IntegrityError:
        return jsonify({"success": False, "error": "This custom key already exists."}), 400
    except Exception as e:
        return jsonify({"success": False, "error": f"Server Error: {str(e)}"}), 500

@app.route('/api/admin/keys', methods=['POST'])
def admin_get_keys():
    try:
        data = request.json
        if data.get('admin_password') != ADMIN_PASSWORD:
            return jsonify({"success": False, "error": "Unauthorized"}), 401
        conn = get_db_connection()
        c = conn.cursor()
        c.execute("SELECT key, label, api_type, expires_at, call_limit, calls_used, status FROM keys ORDER BY rowid DESC")
        rows = c.fetchall()
        conn.close()
        keys = [{"key": r[0], "label": r[1], "api_type": r[2], "expires_at": r[3],
                 "call_limit": r[4], "calls_used": r[5], "status": r[6] if r[6] else 'active'} for r in rows]
        return jsonify({"success": True, "keys": keys})
    except Exception as e:
        return jsonify({"success": False, "error": f"Database Error: {str(e)}"}), 500

@app.route('/api/admin/action', methods=['POST'])
def admin_action():
    try:
        data = request.json
        if data.get('admin_password') != ADMIN_PASSWORD:
            return jsonify({"success": False, "error": "Unauthorized"}), 401
        action, key = data.get('action'), data.get('key')
        conn = get_db_connection()
        c = conn.cursor()
        if action == 'delete':
            c.execute("DELETE FROM keys WHERE key=?", (key,))
        elif action == 'toggle':
            c.execute("UPDATE keys SET status = CASE WHEN status = 'active' THEN 'disabled' ELSE 'active' END WHERE key=?", (key,))
        elif action == 'expire':
            yesterday = (datetime.now() - timedelta(days=1)).isoformat()
            c.execute("UPDATE keys SET expires_at=? WHERE key=?", (yesterday, key))
        conn.commit()
        conn.close()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# ============================================================
# UNIVERSAL BRANDING SCRUBBER
# ============================================================
TOP_LEVEL_JUNK = {
    "key_info", "key", "api_key", "expires", "limit", "remaining",
    "used", "response_ms", "status"
}

BRANDING_KEY_BLACKLIST = {
    "dev", "developer", "developers", "credit", "credits", "author", "creator",
    "made_by", "madeby", "coded_by", "owner", "powered_by", "powered_by_store",
    "poweredby", "join", "channel", "tg_channel", "telegram_channel", "telegram",
    "store", "shop", "buy", "contact", "support"
}

BRANDING_REPLACEMENTS = {
    # Old APIs
    "@dimpiiix": YOUR_OWNER,
    "dimpiiix": YOUR_OWNER.lstrip('@'),
    "@dimpiii_osints": YOUR_JOIN_TAG,
    "dimpiii_osints": YOUR_JOIN_TAG.lstrip('@'),
    "@CodeX_143": YOUR_OWNER,
    "CodeX_143": YOUR_OWNER.lstrip('@'),
    "@Dwc_Avoid": YOUR_JOIN_TAG,
    "Dwc_Avoid": YOUR_JOIN_TAG.lstrip('@'),
    # New Base44 / Altaf API
    "@CodeXdev": YOUR_OWNER,
    "CodeXdev": YOUR_OWNER.lstrip('@'),
    "altaf-api-maker": "osint-proxy",
    "base44.app": "render.com",
    # Telegram links
    "t.me/dimpiiix": "t.me/zeshannn",
    "t.me/dimpiii_osints": "t.me/zeshannn",
    "t.me/CodeX_143": "t.me/zeshannn",
}

def _scrub_string(s: str) -> str:
    for old, new in BRANDING_REPLACEMENTS.items():
        s = s.replace(old, new)
    return s

def _clean_obj(obj):
    if isinstance(obj, dict):
        cleaned = {}
        for k, v in obj.items():
            k_low = str(k).strip().lower()
            if k_low in BRANDING_KEY_BLACKLIST:
                continue
            cleaned[k] = _clean_obj(v)
        return cleaned
    elif isinstance(obj, list):
        return [_clean_obj(item) for item in obj]
    elif isinstance(obj, str):
        return _scrub_string(obj)
    return obj

def _brand_response(data: dict, key_details: dict = None) -> dict:
    if not isinstance(data, dict):
        data = {}

    # 1. Remove top-level metadata/junk from upstream
    for junk_key in list(data.keys()):
        if str(junk_key).strip().lower() in TOP_LEVEL_JUNK:
            data.pop(junk_key, None)

    # 2. Recursively scrub any upstream branding keys/values
    data = _clean_obj(data)

    # 3. Inject OUR universal branding
    data["Dev"] = YOUR_OWNER
    data["Join"] = YOUR_JOIN_TAG
    data["owner"] = YOUR_OWNER
    data["powered_by"] = YOUR_POWERED_BY
    data["powered_by_store"] = YOUR_POWERED_BY_URL

    # 4. Add our key_info
    if key_details:
        data["key_info"] = key_details

    data.setdefault("success", True)
    data.setdefault("version", "69")
    return data

# ============================================================
# FETCH LOGIC
# ============================================================
def _fetch_with_fallback(target_url: str):
    error_log = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
    }

    # 1. Direct httpx
    try:
        response = httpx.get(target_url, headers=headers, timeout=15, verify=False, follow_redirects=True)
        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                error_log.append("Direct httpx: non-JSON response")
        else:
            error_log.append(f"Direct httpx failed: {response.status_code}")
    except Exception as e:
        error_log.append(f"Direct httpx error: {str(e)}")

    # 2. Cloudscraper basic
    try:
        scraper = cloudscraper.create_scraper()
        response = scraper.get(target_url, timeout=15, verify=False)
        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                error_log.append("Cloudscraper: non-JSON response")
        else:
            error_log.append(f"Cloudscraper failed: {response.status_code}")
    except Exception as e:
        error_log.append(f"Cloudscraper error: {str(e)}")

    # 3. Jina fallback
    try:
        jina_url = f"https://r.jina.ai/{target_url}"
        response = httpx.get(jina_url, headers=headers, timeout=20, verify=False)
        if response.status_code == 200:
            text = response.text.strip()
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                match = re.search(r'\{.*\}', text, re.DOTALL)
                if match:
                    try:
                        return json.loads(match.group(0))
                    except json.JSONDecodeError:
                        pass
    except Exception as e:
        error_log.append(f"Jina error: {str(e)}")

    raise Exception(" | ".join(error_log))

# ============================================================
# ENDPOINT 1: Num2Info
# ============================================================
@app.route('/api/num2info', methods=['GET'])
def proxy_num2info():
    api_key = request.args.get('key')
    if not api_key:
        return jsonify({"success": False, "error": "Missing API Key"}), 401

    is_valid, msg, key_details = is_key_valid(api_key, "num2info")

    if not is_valid and msg == "expired":
        return jsonify({
            "success": False,
            "error": "Your API key has expired.",
            "expired_on": key_details.get("expires_at"),
            "owner": YOUR_OWNER,
            "powered_by": YOUR_POWERED_BY,
            "message": "DM to purchase paid API",
            "buy": YOUR_POWERED_BY_URL
        }), 403

    if not is_valid:
        return jsonify({"success": False, "error": msg}), 403

    num = request.args.get('num')
    if not num:
        return jsonify({"success": False, "error": "Missing 'num' parameter"}), 400
    if not TARGET_NUM2INFO:
        return jsonify({"success": False, "error": "Server config error."}), 500

    if "{number}" in TARGET_NUM2INFO:
        target_url = TARGET_NUM2INFO.replace("{number}", num)
    else:
        target_url = f"{TARGET_NUM2INFO}{num}"

    try:
        parsed = _fetch_with_fallback(target_url)

        # No Data Found check
        if not parsed or parsed.get("status") is False or \
           (isinstance(parsed.get("phone"), list) and len(parsed.get("phone")) == 0) or \
           parsed.get("success") is False or bool(parsed.get("error")):
            return jsonify({
                "success": False,
                "error": "No Data Found",
                "owner": YOUR_OWNER,
                "powered_by": YOUR_POWERED_BY,
                "message": "The requested data could not be found."
            }), 404

        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

# ============================================================
# ENDPOINT 2: TG2Num
# ============================================================
@app.route('/api/tg2num', methods=['GET'])
def proxy_tg2num():
    api_key = request.args.get('key')
    if not api_key:
        return jsonify({"success": False, "error": "Missing API Key"}), 401

    is_valid, msg, key_details = is_key_valid(api_key, "tg2num")

    if not is_valid and msg == "expired":
        return jsonify({
            "success": False,
            "error": "Your API key has expired.",
            "expired_on": key_details.get("expires_at"),
            "owner": YOUR_OWNER,
            "powered_by": YOUR_POWERED_BY,
            "message": "DM to purchase paid API",
            "buy": YOUR_POWERED_BY_URL
        }), 403

    if not is_valid:
        return jsonify({"success": False, "error": msg}), 403

    query = request.args.get('query')
    if not query:
        return jsonify({"success": False, "error": "Missing 'query' parameter"}), 400
    if not TARGET_TG2NUM:
        return jsonify({"success": False, "error": "Server config error."}), 500

    if "{query}" in TARGET_TG2NUM:
        target_url = TARGET_TG2NUM.replace("{query}", query)
    elif "{number}" in TARGET_TG2NUM:
        target_url = TARGET_TG2NUM.replace("{number}", query)
    else:
        target_url = f"{TARGET_TG2NUM}{query}"

    try:
        parsed = _fetch_with_fallback(target_url)

        # No Data Found check
        if not parsed or parsed.get("status") is False or parsed.get("success") is False or bool(parsed.get("error")):
            return jsonify({
                "success": False,
                "error": "No Data Found",
                "owner": YOUR_OWNER,
                "powered_by": YOUR_POWERED_BY,
                "message": "The requested data could not be found."
            }), 404

        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

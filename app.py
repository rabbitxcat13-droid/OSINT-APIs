import os
import json
import re
import sqlite3
import secrets
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template
import httpx
import cloudscraper

# Try importing the dedicated InfinityFree bypass module
try:
    from infinityfree import Bypasse
    HAS_INFINITYFREE = True
except ImportError:
    HAS_INFINITYFREE = False

app = Flask(__name__)

# ============================================================
# YOUR BRANDING
# ============================================================
YOUR_OWNER          = "@z3shann"
YOUR_POWERED_BY     = "⏤͟͟͞͞^᪲᪲Ꮓᴇᴇ፝֟ѕнαии ♡—"
YOUR_POWERED_BY_URL = "https://t.me/zeshannn"

# ============================================================
# ENV & ADMIN CONFIG
# ============================================================
TARGET_NUM2INFO = os.environ.get("TARGET_NUM2INFO")
TARGET_TG2NUM   = os.environ.get("TARGET_TG2NUM")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

# ============================================================
# DATABASE SETUP (SQLite)
# ============================================================
def init_db():
    conn = sqlite3.connect('api_keys.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS keys
                 (key TEXT PRIMARY KEY, label TEXT, api_type TEXT, expires_at TEXT, call_limit INTEGER, calls_used INTEGER)''')
    conn.commit()
    conn.close()

init_db()

def is_key_valid(key, requested_api):
    conn = sqlite3.connect('api_keys.db')
    c = conn.cursor()
    c.execute("SELECT expires_at, call_limit, calls_used, api_type FROM keys WHERE key=?", (key,))
    row = c.fetchone()
    
    if not row:
        conn.close()
        return False, "Invalid API Key"
    
    expires_at = datetime.fromisoformat(row[0])
    call_limit = row[1]
    calls_used = row[2]
    api_type = row[3]
    
    if datetime.now() > expires_at:
        conn.close()
        return False, "API Key Expired"
        
    if calls_used >= call_limit:
        conn.close()
        return False, "Call Limit Exceeded"
        
    if api_type != "both" and api_type != requested_api:
        conn.close()
        return False, f"This key is not valid for {requested_api}"

    c.execute("UPDATE keys SET calls_used = calls_used + 1 WHERE key=?", (key,))
    conn.commit()
    conn.close()
    return True, "Valid"

# ============================================================
# ROUTES
# ============================================================
@app.route('/', methods=['GET'])
def landing():
    return render_template('index.html', owner=YOUR_OWNER, powered_by=YOUR_POWERED_BY, powered_by_url=YOUR_POWERED_BY_URL)

@app.route('/health', methods=['GET', 'HEAD'])
def health_check():
    return "", 200

@app.route('/api/generate', methods=['POST'])
def generate_key():
    data = request.json
    if data.get('admin_password') != ADMIN_PASSWORD:
        return jsonify({"success": False, "error": "Unauthorized: Wrong Admin Password"}), 401
        
    label = data.get('label', 'My Key')
    api_type = data.get('api_type', 'both')
    days = int(data.get('days', 30))
    limit = int(data.get('limit', 1000))
    
    custom_key = data.get('custom_key', '').strip()
    new_key = custom_key if custom_key else "osint_" + secrets.token_hex(16)
    
    expires_at = (datetime.now() + timedelta(days=days)).isoformat()
    
    try:
        conn = sqlite3.connect('api_keys.db')
        c = conn.cursor()
        c.execute("INSERT INTO keys (key, label, api_type, expires_at, call_limit, calls_used) VALUES (?, ?, ?, ?, ?, 0)",
                  (new_key, label, api_type, expires_at, limit))
        conn.commit()
        conn.close()
    except sqlite3.IntegrityError:
        return jsonify({"success": False, "error": "This custom key already exists. Please try a different name."}), 400
    except Exception as e:
        return jsonify({"success": False, "error": f"Database error: {str(e)}"}), 500
    
    return jsonify({
        "success": True, 
        "api_key": new_key,
        "label": label,
        "api_type": api_type,
        "expires_in": f"{days} days",
        "call_limit": limit
    })

# ============================================================
# Helpers
# ============================================================
def _brand_response(data: dict) -> dict:
    if not isinstance(data, dict): return data
    
    # 1. Force our branding
    data["owner"] = YOUR_OWNER
    data["powered_by"] = YOUR_POWERED_BY
    data["powered_by_store"] = YOUR_POWERED_BY_URL
    
    # 2. Remove target API junk & credits (Added credit, developer, response_ms, status)
    junk_keys = (
        "key_info", "key", "Key", "api_key", "expires", "limit", 
        "remaining", "used", "credits", "credit", "developer", 
        "response_ms", "status"
    )
    
    for junk_key in junk_keys:
        data.pop(junk_key, None)
        
    data.setdefault("success", True)
    data.setdefault("version", "69")
    return data

def _fetch_with_fallback(target_url: str):
    error_log = []
    
    # Strategy 1: Advanced Cloudscraper (Handles Vercel & bypasses WAF)
    try:
        scraper = cloudscraper.create_scraper(
            browser={'browser': 'chrome', 'platform': 'windows', 'mobile': False},
            enable_stealth=True, 
            auto_refresh_on_403=True
        )
        response = scraper.get(target_url, timeout=20)
        
        if response.status_code == 200:
            try:
                return response.json()
            except ValueError:
                error_log.append("Cloudscraper got 200 but not valid JSON.")
        else:
            error_log.append(f"Cloudscraper failed with status {response.status_code}")
    except Exception as e:
        error_log.append(f"Cloudscraper Error: {str(e)}")

    # Strategy 2: Dedicated InfinityFree Bypass
    if HAS_INFINITYFREE:
        try:
            response = Bypasse.get(target_url)
            if response.status_code == 200 and "<html" not in response.text.lower():
                return response.json()
            else:
                error_log.append("InfinityFree Bypass returned non-JSON.")
        except Exception as e:
            error_log.append(f"InfinityFree Bypass Error: {str(e)}")

    # Strategy 3: Jina.ai Reader
    try:
        jina_url = f"https://r.jina.ai/{target_url}"
        response = httpx.get(jina_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
        if response.status_code == 200:
            match = re.search(r'\{.*\}', response.text, re.DOTALL)
            if match: 
                return json.loads(match.group(0))
            else: 
                error_log.append("Jina returned no JSON.")
        else: 
            error_log.append(f"Jina failed with status {response.status_code}")
    except Exception as e:
        error_log.append(f"Jina Error: {str(e)}")

    # Agar sab fail ho jayein
    raise Exception(" | ".join(error_log))

# ============================================================
# ENDPOINT 1: Num2Info
# ============================================================
@app.route('/api/num2info', methods=['GET'])
def proxy_num2info():
    api_key = request.args.get('key')
    if not api_key: return jsonify({"success": False, "error": "Missing API Key"}), 401
        
    is_valid, msg = is_key_valid(api_key, "num2info")
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    num = request.args.get('num')
    if not num: return jsonify({"success": False, "error": "Missing 'num' parameter"}), 400
    if not TARGET_NUM2INFO: return jsonify({"success": False, "error": "Server config error."}), 500

    target_url = f"{TARGET_NUM2INFO}{num}"
    try:
        parsed = _fetch_with_fallback(target_url)
        return jsonify(_brand_response(parsed))
    except Exception as e:
        return jsonify({"success": False, "error": "Target API is down or blocking requests.", "debug": str(e)}), 504

# ============================================================
# ENDPOINT 2: TG2Num
# ============================================================
@app.route('/api/tg2num', methods=['GET'])
def proxy_tg2num():
    api_key = request.args.get('key')
    if not api_key: return jsonify({"success": False, "error": "Missing API Key"}), 401
        
    is_valid, msg = is_key_valid(api_key, "tg2num")
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    query = request.args.get('query')
    if not query: return jsonify({"success": False, "error": "Missing 'query' parameter"}), 400
    if not TARGET_TG2NUM: return jsonify({"success": False, "error": "Server config error."}), 500

    target_url = f"{TARGET_TG2NUM}{query}"
    try:
        parsed = _fetch_with_fallback(target_url)
        return jsonify(_brand_response(parsed))
    except Exception as e:
        return jsonify({"success": False, "error": "Target API is down or blocking requests.", "debug": str(e)}), 504

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

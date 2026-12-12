import os
import json
import re
import sqlite3
import secrets
from datetime import datetime, timedelta
from flask import Flask, request, jsonify, render_template
import httpx
import cloudscraper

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
def get_db_connection():
    conn = sqlite3.connect('api_keys.db', check_same_thread=False)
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
    call_limit = row[1]
    calls_used = row[2]
    api_type = row[3]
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
    return render_template('index.html', owner=YOUR_OWNER, powered_by=YOUR_POWERED_BY, powered_by_url=YOUR_POWERED_BY_URL)

@app.route('/health', methods=['GET', 'HEAD'])
def health_check():
    return "", 200

@app.route('/api/generate', methods=['POST'])
def generate_key():
    try:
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
        
        keys = []
        for r in rows:
            keys.append({
                "key": r[0], "label": r[1], "api_type": r[2], 
                "expires_at": r[3], "call_limit": r[4], 
                "calls_used": r[5], "status": r[6] if r[6] else 'active'
            })
        return jsonify({"success": True, "keys": keys})
    except Exception as e:
        return jsonify({"success": False, "error": f"Database Error: {str(e)}"}), 500

@app.route('/api/admin/action', methods=['POST'])
def admin_action():
    try:
        data = request.json
        if data.get('admin_password') != ADMIN_PASSWORD:
            return jsonify({"success": False, "error": "Unauthorized"}), 401
            
        action = data.get('action')
        key = data.get('key')
        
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
# HELPERS & FETCH LOGIC
# ============================================================
def _brand_response(data: dict, key_details: dict = None) -> dict:
    if not isinstance(data, dict): data = {}
    
    data["owner"] = YOUR_OWNER
    data["powered_by"] = YOUR_POWERED_BY
    data["powered_by_store"] = YOUR_POWERED_BY_URL
    
    junk_keys = (
        "key_info", "key", "Key", "api_key", "expires", "limit", 
        "remaining", "used", "credits", "credit", "developer", 
        "response_ms", "status"
    )
    for junk_key in junk_keys:
        data.pop(junk_key, None)
        
    if key_details:
        data["key_info"] = key_details
        
    data.setdefault("success", True)
    data.setdefault("version", "69")
    return data

def _fetch_with_fallback(target_url: str):
    error_log = []
    
    # Strategy 1: Cloudscraper
    try:
        scraper = cloudscraper.create_scraper(enable_stealth=True, auto_refresh_on_403=True)
        response = scraper.get(target_url, timeout=15, verify=False)
        if response.status_code == 200 and "<html" not in response.text.lower():
            return response.json()
        else:
            error_log.append("Cloudscraper failed")
    except Exception:
        error_log.append("Cloudscraper Error")

    # Strategy 2: Codetabs Proxy
    try:
        proxy_url = f"https://api.codetabs.com/v1/proxy?quest={target_url}"
        response = httpx.get(proxy_url, timeout=15, verify=False)
        if response.status_code == 200 and "<html" not in response.text.lower():
            return response.json()
        else:
            error_log.append("Codetabs failed")
    except Exception:
        error_log.append("Codetabs Error")

    # Strategy 3: AllOrigins Proxy
    try:
        proxy_url = f"https://api.allorigins.win/raw?url={target_url}"
        response = httpx.get(proxy_url, timeout=15, verify=False)
        if response.status_code == 200 and "<html" not in response.text.lower():
            return response.json()
        else:
            error_log.append("AllOrigins failed")
    except Exception:
        error_log.append("AllOrigins Error")

    # Strategy 4: Jina.ai Reader
    try:
        jina_url = f"https://r.jina.ai/{target_url}"
        response = httpx.get(jina_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15, verify=False)
        if response.status_code == 200:
            match = re.search(r'\{.*\}', response.text, re.DOTALL)
            if match: return json.loads(match.group(0))
    except Exception:
        error_log.append("Jina Error")

    raise Exception(" | ".join(error_log))

@app.route('/api/num2info', methods=['GET'])
def proxy_num2info():
    api_key = request.args.get('key')
    if not api_key: return jsonify({"success": False, "error": "Missing API Key"}), 401
    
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
        
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    num = request.args.get('num')
    if not num: return jsonify({"success": False, "error": "Missing 'num' parameter"}), 400
    if not TARGET_NUM2INFO: return jsonify({"success": False, "error": "Server config error."}), 500

    try:
        parsed = _fetch_with_fallback(f"{TARGET_NUM2INFO}{num}")
        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

@app.route('/api/tg2num', methods=['GET'])
def proxy_tg2num():
    api_key = request.args.get('key')
    if not api_key: return jsonify({"success": False, "error": "Missing API Key"}), 401
    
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
        
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    query = request.args.get('query')
    if not query: return jsonify({"success": False, "error": "Missing 'query' parameter"}), 400
    if not TARGET_TG2NUM: return jsonify({"success": False, "error": "Server config error."}), 500

    try:
        parsed = _fetch_with_fallback(f"{TARGET_TG2NUM}{query}")
        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)"powered_by": YOUR_POWERED_BY,
            "message": "DM to purchase paid API",
            "buy": YOUR_POWERED_BY_URL
        }), 403
        
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    num = request.args.get('num')
    if not num: return jsonify({"success": False, "error": "Missing 'num' parameter"}), 400
    if not TARGET_NUM2INFO: return jsonify({"success": False, "error": "Server config error."}), 500

    try:
        parsed = _fetch_with_fallback(f"{TARGET_NUM2INFO}{num}")
        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

# ============================================================
# ENDPOINT 2: TG2Num
# ============================================================
@app.route('/api/tg2num', methods=['GET'])
def proxy_tg2num():
    api_key = request.args.get('key')
    if not api_key: return jsonify({"success": False, "error": "Missing API Key"}), 401
    
    is_valid, msg, key_details = is_key_valid(api_key, "tg2num")
    
    # Custom Expired Response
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
        
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    query = request.args.get('query')
    if not query: return jsonify({"success": False, "error": "Missing 'query' parameter"}), 400
    if not TARGET_TG2NUM: return jsonify({"success": False, "error": "Server config error."}), 500

    try:
        parsed = _fetch_with_fallback(f"{TARGET_TG2NUM}{query}")
        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)pp.route('/api/tg2num', methods=['GET'])
def proxy_tg2num():
    api_key = request.args.get('key')
    if not api_key: return jsonify({"success": False, "error": "Missing API Key"}), 401
    
    is_valid, msg, key_details = is_key_valid(api_key, "tg2num")
    if not is_valid: return jsonify({"success": False, "error": msg}), 403

    query = request.args.get('query')
    if not query: return jsonify({"success": False, "error": "Missing 'query' parameter"}), 400
    if not TARGET_TG2NUM: return jsonify({"success": False, "error": "Server config error."}), 500

    try:
        parsed = _fetch_with_fallback(f"{TARGET_TG2NUM}{query}")
        return jsonify(_brand_response(parsed, key_details))
    except Exception as e:
        return jsonify({"success": False, "error": "Upstream unreachable.", "debug": str(e)}), 504

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 10000))
    app.run(host='0.0.0.0', port=port)

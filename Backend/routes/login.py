from flask import Blueprint, request, jsonify, make_response
from db_config import get_db
from werkzeug.security import check_password_hash, generate_password_hash
import datetime, json, jwt, threading, sys, os, random, subprocess
from config import SECRET_KEY
from bson import ObjectId

try:
    # Assuming news_feed.py is in the same 'routes' folder or accessible
    from .news_feed import clear_news_cache
except ImportError as e:
    print(f"⚠️ WARNING: Could not import clear_news_cache: {e}. Cache won't be cleared on logout.")
    clear_news_cache = None

login_bp = Blueprint("login", __name__)

def send_email_node(data):
    """
    Executes the node mailer script in a separate thread.
    Expects data to be a dict like {"email": "...", "type": "...", "otp": "..."}
    """
    try:
        process = subprocess.Popen(
            ["node", "mailer.js"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8'
        )
        stdout, stderr = process.communicate(json.dumps(data))
        
        if process.returncode == 0:
            # Check if stdout has content before printing
            if stdout and stdout.strip():
                print(f"✅ Mailer output: {stdout.strip()}")
        else:
            print(f"❌ Mailer error: {stderr.strip()}")
            
    except Exception as e:
        print(f"❌ Mailer thread exception: {e}")
    
# --- MODIFIED: Login Route ---
@login_bp.route("/login", methods=["POST"])
def login():
    data = request.get_json()
    email = data.get("email")
    password = data.get("password")

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    db = get_db()
    try:
        # 1. Fetch user (SQL SELECT replacement)
        user = db.users_auth.find_one({"email": email})

        if not user or not check_password_hash(user["password"], password):
            return jsonify({"error": "Invalid email or password"}), 401
        
        if not user.get('is_verified', False):
            return jsonify({"error": "Account not verified. Check your email."}), 403

        # 2. Encode JWT 
        # IMPORTANT: Convert user["_id"] (ObjectId) to str()
        token = jwt.encode(
            {
                "user_id": str(user["_id"]), 
                "is_admin": user.get("is_admin", False),
                "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=2)
            },
            SECRET_KEY,
            algorithm="HS256"
        )

        resp = make_response(jsonify({
            "message": "Login success",
            "is_admin": user.get("is_admin", False),
            "fullName": user["full_name"]
        }))
        
        resp.set_cookie("token", token, httponly=True, max_age=7200, path="/", samesite='Lax')
        return resp

    except Exception as e:
        print("❌ Login error:", e)
        return jsonify({"error": "Server error"}), 500

# --- Logout route (Logic stays same, just uses JWT) ---
@login_bp.route("/logout", methods=["POST"])
def logout():
    user_id = None
    token = request.cookies.get("token")
    if token:
        try:
            data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"], options={"verify_exp": False})
            user_id = data.get("user_id")
        except:
            pass

    if user_id and clear_news_cache:
        clear_news_cache(user_id)

    resp = make_response(jsonify({"message": "Successfully logged out"}))
    resp.set_cookie("token", "", expires=0, max_age=0, httponly=True, path="/", samesite='Lax')
    return resp, 200

# --- UPDATED: Forgot Password Routes ---

@login_bp.route("/forgot-password-send-otp", methods=["POST"])
def forgot_password_send_otp():
    data = request.get_json()
    email = data.get("email")
    if not email: return jsonify({"error": "Email is required"}), 400

    db = get_db()
    try:
        user = db.users_auth.find_one({"email": email})
        if not user: return jsonify({"error": "Email not found."}), 404

        otp = str(random.randint(1000, 9999))
        expiry = datetime.datetime.now() + datetime.timedelta(minutes=10)

        # SQL UPDATE replacement
        db.users_auth.update_one(
            {"email": email},
            {"$set": {"otp": otp, "otp_expiry": expiry}}
        )

        threading.Thread(target=send_email_node, args=({"email": email, "otp": otp, "type": "reset_otp"},)).start()
        return jsonify({"message": "OTP sent."}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@login_bp.route("/forgot-password-verify-otp", methods=["POST"])
def forgot_password_verify_otp():
    data = request.get_json()
    email = data.get("email")
    otp_entered = data.get("otp", "").strip()
    
    db = get_db()
    user = db.users_auth.find_one({"email": email})
    
    if not user or (user.get("otp") or "").strip() != otp_entered:
        return jsonify({"error": "Invalid OTP"}), 400
    
    if datetime.datetime.now() > user["otp_expiry"]:
        return jsonify({"error": "OTP Expired"}), 400
        
    return jsonify({"message": "Verified"}), 200

@login_bp.route("/reset-password", methods=["POST"])
def reset_password():
    data = request.get_json()
    email = data.get("email")
    new_password = data.get("new_password")
    
    db = get_db()
    try:
        hashed_pw = generate_password_hash(new_password)
        
        # Update password and clear the OTP fields
        db.users_auth.update_one(
            {"email": email},
            {
                "$set": {"password": hashed_pw},
                "$unset": {"otp": "", "otp_expiry": ""}
            }
        )
        
        threading.Thread(target=send_email_node, args=({"email": email, "type": "reset_success"},)).start()
        return jsonify({"message": "Password reset success"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500
from flask import Blueprint, request, jsonify, make_response
from db_config import get_db
from werkzeug.security import generate_password_hash
# --- Added imports ---
import threading
import subprocess, random, datetime
import json
from config import SECRET_KEY
#---------------------

signup_bp = Blueprint("signup", __name__)

def send_verification_email(email, otp):
    """Runs the Node.js mailer in a background thread for verification."""
    print(f"--- Starting verification email thread for {email} ---")
    try:
        # Note: We send 'otp' here, not 'fullName'.
        # mailer.js will see 'otp' and send the OTP email template.
        payload = json.dumps({"email": email, "otp": otp})
        process = subprocess.Popen(
            ["node", "mailer.js"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8'
        )
        stdout, stderr = process.communicate(payload)
        if process.returncode == 0:
            print(f"✅ Verification mailer success for {email}: {stdout.strip()}")
        else:
            print(f"❌ Verification mailer error for {email}: {stderr.strip()}")
    except Exception as e:
        print(f"❌ Verification mailer thread exception: {e}")

# --- Added Helper Function (similar to login.py) ---
def send_welcome_email(email, full_name):
    """Runs the Node.js mailer in a background thread for welcome emails."""
    print(f"--- Starting welcome email thread for {email} ---")
    try:
        process = subprocess.Popen(
            ["node", "mailer.js"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8' # Ensure consistent encoding
        )
        # Pass fullName instead of otp
        payload = json.dumps({"email": email, "fullName": full_name})
        stdout, stderr = process.communicate(payload)

        if process.returncode == 0:
            if stdout and stdout.strip():
                print(f"✅ Welcome mailer success for {email}: {stdout.strip()}")
            else:
                print(f"✅ Welcome mailer completed for {email}.")
        else:
            if stderr and stderr.strip():
                print(f"❌ Welcome mailer error for {email}: {stderr.strip()}")
            else:
                print(f"❌ Welcome mailer failed for {email} (Code: {process.returncode}).")

    except FileNotFoundError:
        print(f"❌ Welcome mailer error: 'node' command not found.")
    except Exception as e:
        print(f"❌ Welcome mailer thread exception: {e}")
#----------------------------------------------------

# Signup Route
@signup_bp.route("/signup", methods=["POST"])
def signup():
    data = request.get_json()
    full_name = data.get("full_name")
    email = data.get("email")
    password = data.get("password")

    if not full_name or not email or not password:
        return jsonify({"error": "All fields are required"}), 400

    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters long."}), 400

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        # 1. Check for existing user (Equivalent to SELECT)
        # We look for the user by email in the 'users_auth' collection
        existing_user = db.users_auth.find_one({"email": email})

        if existing_user and existing_user.get('is_verified'):
            return jsonify({"error": "Email already registered and verified."}), 400
        
        hashed_password = generate_password_hash(password)
        otp = str(random.randint(1000, 9999))
        expiry = datetime.datetime.now() + datetime.timedelta(minutes=10)

        # 2. Update or Insert (Equivalent to INSERT/UPDATE logic)
        # Using update_one with upsert=True is cleaner in MongoDB
        user_doc = {
            "full_name": full_name,
            "email": email,
            "password": hashed_password,
            "otp": otp,
            "otp_expiry": expiry,
            "is_verified": False,
            "created_at": datetime.datetime.now()
        }

        db.users_auth.update_one(
            {"email": email},
            {"$set": user_doc},
            upsert=True
        )

        # Start verification email thread
        threading.Thread(target=send_verification_email, args=(email, otp)).start()

        return jsonify({"message": "Signup successful. Please check your email to verify your account."}), 201

    except Exception as e:
        print(f"❌ Error in signup: {e}")
        return jsonify({"error": "Server error during registration"}), 500

@signup_bp.route("/verify-account", methods=["POST"])
def verify_account():
    data = request.get_json()
    email = data.get("email")
    otp_entered = data.get("otp", "").strip()

    if not email or not otp_entered:
        return jsonify({"error": "Email and OTP are required."}), 400

    db = get_db()
    try:
        # 1. Fetch user record
        record = db.users_auth.find_one({"email": email})

        if not record:
            return jsonify({"error": "Account not found."}), 404
        
        if record.get('is_verified'):
            return jsonify({"error": "Account already verified. Please log in."}), 400

        # 2. Validate OTP and Expiry
        if (record.get("otp") or "").strip() != otp_entered:
            return jsonify({"error": "Wrong OTP."}), 400

        if datetime.datetime.now() > record.get("otp_expiry"):
            return jsonify({"error": "OTP expired. Please sign up again."}), 400

        # 3. Mark as Verified (Equivalent to UPDATE)
        db.users_auth.update_one(
            {"email": email},
            {
                "$set": {"is_verified": True},
                "$unset": {"otp": "", "otp_expiry": ""} # Remove OTP fields after use
            }
        )

        # Send welcome email in background
        threading.Thread(target=send_welcome_email, args=(email, record["full_name"])).start()

        return jsonify({"message": "Account verified successfully! You can now log in."}), 200

    except Exception as e:
        print(f"❌ Error in verify-account: {e}")
        return jsonify({"error": "Server error during verification"}), 500
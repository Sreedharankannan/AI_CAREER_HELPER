from flask import Blueprint, request, jsonify
import jwt
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from bson import ObjectId  # Needed to query MongoDB _id fields

# A single blueprint for all user profile and detail related routes
user_profile_bp = Blueprint("user_profile", __name__)

# --- Helper: Get User ID from Token ---
def get_user_id(token):
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return data["user_id"]
    except:
        return None

# --- Fetches the user's full name for the dashboard sidebar ---
@user_profile_bp.route("/profile", methods=["GET"])
def get_profile():
    token = request.cookies.get("token")

    if not token:
        return jsonify({"error": "Not logged in"}), 401

    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Invalid or expired session"}), 401

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        # 🔎 Fetch user from DB using ObjectId
        # In MongoDB, the primary key is '_id' and it is an ObjectId type
        user = db.users_auth.find_one({"_id": ObjectId(user_id)})

        if not user:
            return jsonify({"error": "User not found"}), 404

        return jsonify({"fullName": user.get("full_name", "User")})

    except Exception as e:
        print(f"❌ Error in get_profile: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500


# --- Fetches the user's complete details for the profile view ---
@user_profile_bp.route("/details", methods=["GET"])
def get_details():
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Not logged in"}), 401

    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Invalid or expired session"}), 401

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        # 🔹 Step 1: Get basic user info (Auth Table)
        user_auth = db.users_auth.find_one({"_id": ObjectId(user_id)})

        if not user_auth:
            return jsonify({"error": "User not found"}), 404

        # 🔹 Step 2: Get extra user details if available (Details Table)
        # Note: We use the string version of user_id for cross-collection reference
        user_extra = db.user_details.find_one({"user_id": user_id})

        # 🔹 Step 3: Merge data
        # MongoDB returns lists natively, so no json.loads() is needed for skills/domain
        data = {
            "fullName": user_auth.get("full_name"),
            "email": user_auth.get("email"),
            "dob": user_extra.get("dob") if user_extra else "",
            "place": user_extra.get("place") if user_extra else "",
            "degree": user_extra.get("degree") if user_extra else "",
            "stream": user_extra.get("stream") if user_extra else "",
            "skills": user_extra.get("skills", []) if user_extra else [],
            "domain": user_extra.get("domain", []) if user_extra else [],
            "college": user_extra.get("college") if user_extra else "",
            "year": user_extra.get("year") if user_extra else "",
            "resume": user_extra.get("resume_path") if user_extra else "",
        }

        return jsonify(data), 200

    except Exception as e:
        print(f"❌ Error in get_details: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500
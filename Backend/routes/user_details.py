import os
import json
import jwt
from flask import Blueprint, request, jsonify
from werkzeug.utils import secure_filename
from PyPDF2 import PdfReader
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from datetime import datetime
import traceback
import threading
from bson import ObjectId # Required for Auth lookup

# --- Background Helpers ---
try:
    from utils.skill_extractor import trigger_skill_extraction
except ImportError:
    trigger_skill_extraction = None

try:
    from routes.news_feed import clear_news_cache
except ImportError:
    clear_news_cache = None

user_details_bp = Blueprint("user_details", __name__)

# === File Storage Paths ===
BASE_DIR = os.path.abspath(os.path.dirname(os.path.abspath(__file__)))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "..", "uploads", "resumes")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@user_details_bp.route("/update", methods=["POST"])
def update_user_details():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Not logged in"}), 401

    try:
        decoded = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = decoded["user_id"] # String version of ID
    except:
        return jsonify({"error": "Invalid or expired session"}), 401

    db = get_db()
    if not db: return jsonify({"error": "Database connection failed"}), 500

    new_resume_processed = False 

    try:
        # 1. Fetch Existing Details (Replacement for SQL SELECT)
        existing = db.user_details.find_one({"user_id": user_id}) or {}

        # 2. Handle Date Formatting
        dob_from_form = request.form.get("dob")
        final_dob = existing.get("dob")
        if dob_from_form:
            try:
                final_dob = datetime.strptime(dob_from_form, '%Y-%m-%d').strftime('%Y-%m-%d')
            except ValueError:
                try:
                    final_dob = datetime.strptime(dob_from_form, '%a, %d %b %Y %H:%M:%S %Z').strftime('%Y-%m-%d')
                except ValueError:
                    pass

        # 3. Handle Lists (MongoDB native - No json.dumps needed!)
        def get_list_from_form(key):
            val = request.form.get(key)
            if val:
                try:
                    parsed = json.loads(val)
                    return parsed if isinstance(parsed, list) else [str(val).strip()]
                except:
                    return [v.strip() for v in val.split(",") if v.strip()]
            return existing.get(key, [])

        # 4. Handle Resume File Upload
        resume_path = existing.get("resume_path")
        resume_file = request.files.get("resume")
        
        if resume_file and resume_file.filename:
            filename = secure_filename(f"{user_id}_{datetime.now().strftime('%Y%m%d%H%M%S')}_{resume_file.filename}")
            resume_save_path = os.path.join(UPLOAD_FOLDER, filename)
            resume_file.save(resume_save_path)
            resume_path = f"uploads/resumes/{filename}"
            new_resume_processed = True

            # Extract text and update extracted_resume_text collection
            extracted_text = extract_resume_text(resume_save_path)
            db.extracted_resume_text.update_one(
                {"user_id": user_id},
                {"$set": {"extracted_text": extracted_text, "updated_at": datetime.now()}},
                upsert=True
            )

        # 5. Perform the UPSERT (Replacement for SQL INSERT/UPDATE logic)
        updated_profile = {
            "dob": final_dob,
            "place": request.form.get("place") or existing.get("place"),
            "degree": request.form.get("degree") or existing.get("degree"),
            "stream": request.form.get("stream") or existing.get("stream"),
            "college": request.form.get("college") or existing.get("college"),
            "year": request.form.get("year") or existing.get("year"),
            "skills": get_list_from_form("skills"), # Real list
            "domain": get_list_from_form("domain"), # Real list
            "resume_path": resume_path,
            "updated_at": datetime.now()
        }

        db.user_details.update_one(
            {"user_id": user_id},
            {"$set": updated_profile},
            upsert=True
        )

        if clear_news_cache: clear_news_cache(user_id)

        # 6. Trigger Skill Extraction
        if new_resume_processed and trigger_skill_extraction:
            threading.Thread(target=trigger_skill_extraction, args=(user_id,)).start()
        
        return jsonify({"success": True, "message": "Profile updated successfully"}), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": "Internal server error"}), 500


@user_details_bp.route("/details", methods=["GET"])
def get_details():
    token = request.cookies.get("token")
    try:
        decoded = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = decoded["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        # Fetch basic auth (using ObjectId) and profile (using string user_id)
        user_auth = db.users_auth.find_one({"_id": ObjectId(user_id)})
        user_profile = db.user_details.find_one({"user_id": user_id}) or {}

        if not user_auth: return jsonify({"error": "User not found"}), 404

        # Notice: skills and domain are already lists from MongoDB!
        data = {
            "fullName": user_auth.get("full_name"),
            "email": user_auth.get("email"),
            "dob": user_profile.get("dob"),
            "place": user_profile.get("place", ""),
            "degree": user_profile.get("degree", ""),
            "stream": user_profile.get("stream", ""),
            "skills": user_profile.get("skills", []),
            "domain": user_profile.get("domain", []),
            "college": user_profile.get("college", ""),
            "year": user_profile.get("year", ""),
            "resume": user_profile.get("resume_path", ""),
        }
        return jsonify(data), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def extract_resume_text(file_path):
    """PDF text extraction logic remains unchanged."""
    text = ""
    try:
        if file_path.lower().endswith(".pdf"):
            reader = PdfReader(file_path)
            for page in reader.pages:
                text += page.extract_text() or ""
    except Exception as e:
        print(f"PDF Error: {e}")
    return text if text.strip() else "No text extracted."
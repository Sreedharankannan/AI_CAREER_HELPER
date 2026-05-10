# routes/saved_jobs.py
from flask import Blueprint, request, jsonify
import jwt
import traceback
from datetime import datetime
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY

saved_jobs_bp = Blueprint('saved_jobs', __name__)

# --- Helper: Get User ID from Token ---
def get_user_id(token):
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return data["user_id"]
    except:
        return None

# --- Route 1: Get ALL saved jobs (full data) ---
@saved_jobs_bp.route('/saved-jobs', methods=['GET'])
def get_saved_jobs():
    """Fetches all full job data for the user from MongoDB."""
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500
    
    try:
        # SQL SELECT replacement: Find all where user_id matches, sort by date
        cursor = db.saved_jobs.find({"user_id": user_id}).sort("saved_at", -1)
        
        job_list = []
        for item in cursor:
            # MongoDB stores objects natively, so 'job_data' is already a dict
            job_data = item.get('job_data', {})
            # Add formatted timestamp for the UI
            if item.get('saved_at'):
                job_data['saved_at_timestamp'] = item['saved_at'].strftime('%d %b %Y, %I:%M %p')
            job_list.append(job_data)

        return jsonify({"saved_jobs": job_list}), 200

    except Exception as e:
        print(f"❌ Error fetching saved jobs: {e}")
        return jsonify({"error": "Internal server error."}), 500

# --- Route 2: Get ONLY the IDs of saved jobs ---
@saved_jobs_bp.route('/saved-jobs/ids', methods=['GET'])
def get_saved_job_ids():
    """Fetches a lightweight list of just the job_ids for frontend UI toggles."""
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        # Fetch only the job_id field to save bandwidth
        cursor = db.saved_jobs.find({"user_id": user_id}, {"job_id": 1})
        id_list = [row['job_id'] for row in cursor]
        
        return jsonify({"saved_job_ids": id_list}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500

# --- Route 3: Save a job ---
@saved_jobs_bp.route('/save-job', methods=['POST'])
def save_job():
    """Saves a job to the user's list. Replaces 'ON DUPLICATE KEY UPDATE'."""
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401
        
    job_data = request.get_json()
    if not job_data or not job_data.get('job_id'):
        return jsonify({"error": "Invalid job data."}), 400

    job_id = job_data.get('job_id')
    db = get_db()
    
    try:
        # update_one with upsert=True is the MongoDB version of 'INSERT ... ON DUPLICATE KEY UPDATE'
        db.saved_jobs.update_one(
            {"user_id": user_id, "job_id": job_id},
            {
                "$set": {
                    "job_data": job_data, # Saved as native object
                    "saved_at": datetime.now()
                }
            },
            upsert=True
        )
        return jsonify({"success": True, "job_id": job_id, "action": "saved"}), 201

    except Exception as e:
        return jsonify({"error": str(e)}), 500

# --- Route 4: Unsave a job ---
@saved_jobs_bp.route('/unsave-job/<job_id>', methods=['DELETE'])
def unsave_job(job_id):
    """Removes a job from the user's saved list."""
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401
        
    db = get_db()
    try:
        # SQL DELETE replacement
        result = db.saved_jobs.delete_one({"user_id": user_id, "job_id": job_id})
        
        if result.deleted_count > 0:
            return jsonify({"success": True, "job_id": job_id, "action": "unsaved"}), 200
        else:
            return jsonify({"success": False, "message": "Job not found."}), 404

    except Exception as e:
        return jsonify({"error": str(e)}), 500
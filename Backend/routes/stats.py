from flask import Blueprint, request, jsonify
import jwt
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from datetime import datetime, timedelta, time
import traceback
from bson import ObjectId

stats_bp = Blueprint('stats', __name__)

def parse_count(data):
    """
    Counts items in a list. MongoDB stores these natively, 
    so we usually just need len().
    """
    if not data:
        return 0
    if isinstance(data, list):
        return len(data)
    if isinstance(data, str):
        # Fallback for old comma-separated strings if any exist
        return len([s for s in data.split(',') if s.strip()])
    return 0

@stats_bp.route('/stats', methods=['GET'])
def get_user_stats():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Unauthorized"}), 401

    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except Exception: return jsonify({"error": "Invalid session"}), 401

    db = get_db()
    
    response_data = {
        "skillRatio": [],
        "weeklyActivity": [],
        "roadmapProgress": [],
        "overallReadiness": 0,
        "readinessTarget": "General Profile" # Default Label
    }

    try:
        # --- 1. SKILL RATIO & TARGET DOMAIN ---
        details_row = db.user_details.find_one({"user_id": user_id})
        # Fetch the MOST RECENT gap analysis to get the target domain
        gap_row = db.skill_gap_analysis.find_one({"user_id": user_id}, sort=[("created_at", -1)])

        acquired_count = parse_count(details_row.get('skills') if details_row else None)
        missing_count = parse_count(gap_row.get('missing_skills') if gap_row else None)
        
        # Get the specific domain name the user is working toward
        if gap_row and gap_row.get('interested_domain'):
            response_data["readinessTarget"] = gap_row['interested_domain']

        total_skills = acquired_count + missing_count
        response_data["overallReadiness"] = round((acquired_count / total_skills * 100)) if total_skills > 0 else 0

        response_data["skillRatio"] = [
            {"name": "Acquired", "value": acquired_count, "color": "#4CC9F0"},
            {"name": "Missing", "value": missing_count, "color": "#F72585"}
        ]

        # --- 2. WEEKLY ACTIVITY (Keep same) ---
        for i in range(6, -1, -1):
            target_date = datetime.now() - timedelta(days=i)
            day_name = target_date.strftime('%a')
            start = datetime.combine(target_date.date(), time.min)
            end = datetime.combine(target_date.date(), time.max)
            count = db.quiz_history.count_documents({"user_id": user_id, "attempted_at": {"$gte": start, "$lte": end}})
            response_data["weeklyActivity"].append({"day": day_name, "score": count * 20})

        # --- 3. ROADMAP STAGES (Keep same) ---
        latest_rd = db.roadmaps.find_one({"user_id": user_id}, sort=[("created_at", -1)])
        if latest_rd:
            roadmap_id_str = str(latest_rd['_id'])
            for idx, stage in enumerate(latest_rd.get("roadmap", [])):
                stage_name = stage.get("stage_title", f"Stage {idx+1}")
                clean_name = stage_name.split(':')[-1].strip() if ':' in stage_name else stage_name
                completed = db.user_roadmap_progress.count_documents({"user_id": user_id, "roadmap_id": roadmap_id_str, "stage_index": idx, "is_completed": True})
                total = len(stage.get("steps", []))
                response_data["roadmapProgress"].append({"stage": clean_name[:12], "progress": round((completed / total * 100)) if total > 0 else 0})

        return jsonify(response_data), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify(response_data), 200
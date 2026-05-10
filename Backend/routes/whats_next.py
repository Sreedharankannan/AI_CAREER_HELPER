# routes/whats_next.py
from flask import Blueprint, jsonify, request
import jwt
import traceback
from bson import ObjectId  # Required for roadmap lookups
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY

whats_next_bp = Blueprint('whats_next', __name__)

# Helper function to check if a skill can be practiced in the IDE
def is_practiceable(skill):
    if not skill: return False
    lower_skill = str(skill).lower().strip()
    PRACTICEABLE_LANGUAGES = ['python', 'java', 'javascript', 'c++', 'cpp', 'c', 'react', 'node', 'js', 'sql']
    return any(lang in lower_skill for lang in PRACTICEABLE_LANGUAGES)

@whats_next_bp.route('/whats-next', methods=['GET'])
def get_whats_next():
    """
    Determines the smartest 'Next Step' for the user by checking progress 
    across Roadmaps, Skill Gaps, and Profile data in MongoDB.
    """
    token = request.cookies.get("token")
    if not token: 
        return jsonify({"error": "Authentication required."}), 401
    
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"] # String version of the ID
    except:
        return jsonify({"error": "Invalid or expired session."}), 401

    db = get_db()
    if not db: 
        return jsonify({"error": "Database connection failed."}), 500
    
    try:
        # --- Priority 1: Check for an active, incomplete roadmap step ---
        # Replacing the SQL JOIN + JSON_EXTRACT logic
        active_progress = db.user_roadmap_progress.find_one(
            {
                "user_id": user_id, 
                "is_unlocked": True, 
                "is_completed": False
            },
            sort=[("stage_index", 1), ("step_index", 1)]
        )
        
        if active_progress:
            # Fetch the actual roadmap document to get the title
            roadmap = db.roadmaps.find_one({"_id": ObjectId(active_progress['roadmap_id'])})
            if roadmap:
                try:
                    # Direct Python indexing into the native BSON object
                    s_idx = active_progress['stage_index']
                    step_idx = active_progress['step_index']
                    next_step_title = roadmap['roadmap'][s_idx]['steps'][step_idx]['title']
                    
                    return jsonify({
                        "type": "ROADMAP_STEP",
                        "payload": {
                            "title": next_step_title,
                            "link": "/Roadmap"
                        }
                    }), 200
                except (KeyError, IndexError):
                    pass # Fall through to next priority if roadmap structure is broken

        # --- Priority 2: Check for missing skills from the last AI analysis ---
        last_analysis = db.skill_gap_analysis.find_one(
            {"user_id": user_id},
            sort=[("created_at", -1)]
        )
        
        if last_analysis and last_analysis.get('missing_skills'):
            # MongoDB stores lists natively - no json.loads() needed
            missing_skills_list = last_analysis['missing_skills']
            practiceable_skills = [skill for skill in missing_skills_list if is_practiceable(skill)]
            
            if practiceable_skills:
                return jsonify({
                    "type": "PRACTICE_SKILLS",
                    "payload": {
                        "skill": practiceable_skills[0], 
                        "link": "/PracticePage"
                    }
                }), 200

        # --- Priority 3: Default action - Run a skill gap analysis based on profile ---
        user_details = db.user_details.find_one({"user_id": user_id})
        if user_details and user_details.get('domain'):
            user_domains = user_details['domain'] # Native list
            if isinstance(user_domains, list) and len(user_domains) > 0:
                return jsonify({
                    "type": "RUN_ANALYSIS",
                    "payload": {
                        "domain": user_domains[0],
                        "link": "/SkillGapAnalysis"
                    }
                }), 200
                
        # --- Priority 4: Welcome / Fallback ---
        return jsonify({
            "type": "WELCOME",
            "payload": {
                "title": "Welcome!",
                "message": "Start by setting up your profile or generating your first roadmap.",
                "link": "/UpdateDetails"
            }
        }), 200

    except Exception as e:
        print(f"❌ Error in /whats-next: {e}")
        traceback.print_exc()
        return jsonify({"error": "Internal server error"}), 500
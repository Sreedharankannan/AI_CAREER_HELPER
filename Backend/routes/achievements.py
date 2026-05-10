from flask import Blueprint, request, jsonify
import jwt
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
import traceback

achievements_bp = Blueprint('achievements', __name__)

@achievements_bp.route('/achievements', methods=['GET'])
def get_achievements():
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Authentication required."}), 401
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]  # This is the string version of the ID
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
        return jsonify({"error": "Invalid or expired session."}), 401

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500
    
    try:
        achievements = {
            "completed_courses": [],
            "skill_analyses": [],
            "practice_history": [],
            "practice_skill_count": 0
        }

        # --- 1. Fetch Completed Roadmap Courses ---
        # We query the 'user_roadmap_progress' collection for completed steps
        progress_cursor = db.user_roadmap_progress.find({
            "user_id": user_id, 
            "is_completed": True
        })

        for progress in progress_cursor:
            # Find the actual roadmap to get the title (Simulating the SQL JOIN)
            roadmap = db.roadmaps.find_one({"_id": progress["roadmap_id"]})
            if roadmap:
                # In MongoDB, we traverse the object directly instead of JSON_EXTRACT
                try:
                    stage_idx = progress["stage_index"]
                    step_idx = progress["step_index"]
                    course_title = roadmap["roadmap"][stage_idx]["steps"][step_idx]["title"]
                except (KeyError, IndexError):
                    course_title = "Unknown Course"

                # Fetch corresponding quiz history if it exists
                # We look for the most recent attempt for this progress ID
                quiz_history = db.quiz_history.find_one(
                    {"progress_id": progress["_id"]},
                    sort=[("attempted_at", -1)]
                )

                achievements["completed_courses"].append({
                    "domain": roadmap.get('domain'),
                    "course_title": course_title,
                    "score": progress.get('test_score'),
                    "quiz_details": quiz_history.get('quiz_data') if quiz_history else None
                })

        # --- 2. Fetch All Skill Gap Analyses ---
        analyses_cursor = db.skill_gap_analysis.find({"user_id": user_id}).sort("created_at", -1)
        
        for analysis in analyses_cursor:
            achievements["skill_analyses"].append({
                "domain": analysis.get('interested_domain'),
                # No json.loads() needed! MongoDB stores these as native lists.
                "missing_skills": analysis.get('missing_skills', []),
                "recommendations": analysis.get('recommended_courses', []),
                "date": analysis['created_at'].strftime('%d %b %Y')
            })
            
        # --- 3. Fetch Practice History ---
        practice_cursor = db.practice_history.find({"user_id": user_id}).sort("attempted_at", -1).limit(5)
        
        practiced_skills = set()
        for attempt in practice_cursor:
            achievements["practice_history"].append({
                "id": str(attempt['_id']),
                "skill": attempt.get('skill'),
                "difficulty": attempt.get('difficulty'),
                "status": attempt.get('overall_status'),
                "date": attempt['attempted_at'].strftime('%d %b %Y'),
                "details": {
                    "skill": attempt.get('skill'),
                    "difficulty": attempt.get('difficulty'),
                    "question_data": attempt.get('question_data'), # Native object
                    "user_code": attempt.get('user_code'),
                    "ai_analysis": attempt.get('ai_analysis'), # Native object
                    "attempted_at": attempt['attempted_at'].strftime('%d %b %Y, %I:%M %p')
                }
            })
            practiced_skills.add(attempt.get('skill'))
            
        # --- 4. Unique skills count ---
        achievements["practice_skill_count"] = len(practiced_skills)

        return jsonify(achievements), 200

    except Exception as e:
        print(f"❌ Error fetching achievements: {e}")
        traceback.print_exc()
        return jsonify({"error": "An internal server error occurred."}), 500
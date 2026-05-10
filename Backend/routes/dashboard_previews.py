from flask import Blueprint, request, jsonify
import jwt
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY

dashboard_previews_bp = Blueprint('dashboard_previews', __name__)

def get_user_id(token):
    """Helper to decode JWT and return user_id string."""
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return data["user_id"]
    except:
        return None

@dashboard_previews_bp.route('/roadmap/latest', methods=['GET'])
def get_latest_roadmap():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        # SQL ORDER BY created_at DESC LIMIT 1 replacement
        latest_record = db.roadmaps.find_one(
            {"user_id": user_id},
            sort=[("created_at", -1)]
        )

        if not latest_record:
            return jsonify({"message": "No roadmap found."}), 200

        # MongoDB stores JSON natively, so roadmap_data is already a dict!
        roadmap_data = latest_record.get('roadmap', [])
        
        first_stage_title = "First Steps"
        if len(roadmap_data) > 0:
            first_stage_title = roadmap_data[0].get('stage_title', 'First Steps')
        
        summary = {
            "domain": latest_record.get('domain'),
            "first_stage": first_stage_title
        }
        return jsonify({"roadmap": summary}), 200

    except Exception as e:
        print(f"❌ Error fetching latest roadmap: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500


@dashboard_previews_bp.route('/skill-gap/latest', methods=['GET'])
def get_latest_analysis():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        latest_record = db.skill_gap_analysis.find_one(
            {"user_id": user_id},
            sort=[("created_at", -1)]
        )

        if not latest_record:
            return jsonify({"message": "No analysis found for this user."}), 200

        # Note: missing_skills is already a list in MongoDB
        return jsonify({
            "analysis": {
                "interested_domain": latest_record.get('interested_domain'),
                "missing_skills": latest_record.get('missing_skills', [])
            }
        }), 200

    except Exception as e:
        print(f"❌ Error fetching latest analysis: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500


@dashboard_previews_bp.route('/learning-recommendations/latest', methods=['GET'])
def get_latest_recommendations_summary():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        latest_record = db.learning_recommendations.find_one(
            {"user_id": user_id},
            sort=[("generated_at", -1)]
        )

        if not latest_record:
            return jsonify({"message": "No recommendations found."}), 200

        # No json.loads() needed!
        recommendations_list = latest_record.get('recommendations', [])
        topics = [rec.get('topic', 'N/A') for rec in recommendations_list]

        return jsonify({"recommendations_summary": {"topics": topics}}), 200

    except Exception as e:
        print(f"❌ Error fetching recommendations: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500


@dashboard_previews_bp.route('/achievements/summary', methods=['GET'])
def get_achievements_summary():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        # SQL COUNT(*) replacement
        completed_count = db.user_roadmap_progress.count_documents({
            "user_id": user_id, 
            "is_completed": True
        })

        analysis_count = db.skill_gap_analysis.count_documents({"user_id": user_id})

        summary = {
            "completed_courses": completed_count,
            "skill_analyses_count": analysis_count
        }
        return jsonify({"summary": summary}), 200

    except Exception as e:
        print(f"❌ Error fetching achievements summary: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500


@dashboard_previews_bp.route('/job-search/latest', methods=['GET'])
def get_latest_job_search():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id:
        return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        latest_search = db.job_recommendation_history.find_one(
            {"user_id": user_id},
            sort=[("created_at", -1)]
        )

        if not latest_search:
            return jsonify({"message": "No job searches found."}), 200

        # Native MongoDB lists - no json.loads()
        recommendations_list = latest_search.get('recommendations', [])

        summary = {
            "base_queries": latest_search.get('base_queries', 'N/A'),
            "locations": latest_search.get('locations', []),
            "job_count": len(recommendations_list)
        }
        
        return jsonify({"latest_search": summary}), 200

    except Exception as e:
        print(f"❌ Error fetching latest job search: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500
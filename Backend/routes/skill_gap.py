from flask import Blueprint, request, jsonify
import json
import re
import jwt
import traceback
from datetime import datetime
from bson import ObjectId
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model

skill_gap_bp = Blueprint('skill_gap', __name__)

# --- 1. GET User Skills Route ---
@skill_gap_bp.route('/skill-gap/skills', methods=['GET'])
def get_user_skills():
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Authentication required."}), 401
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except:
        return jsonify({"error": "Invalid or expired session."}), 401

    db = get_db()
    try:
        # MongoDB returns lists natively - no json.loads() needed!
        manual_skills = []
        extracted_skills = []

        # Query 1: Manual skills from user_details
        user_details = db.user_details.find_one({"user_id": user_id})
        if user_details and user_details.get('skills'):
            manual_skills = user_details['skills']

        # Query 2: Extracted skills from extract_skills
        extracted_doc = db.extract_skills.find_one({"user_id": user_id})
        if extracted_doc and extracted_doc.get('skills'):
            extracted_skills = extracted_doc['skills']

        # Combine, deduplicate, and format exactly as your original logic
        combined_raw = manual_skills + extracted_skills
        combined_clean = [str(s).strip() for s in combined_raw if s is not None and str(s).strip()]

        # Deduplicate case-insensitively but keep original casing (last occurrence)
        unique_skills_dict = {skill.lower(): skill for skill in reversed(combined_clean)}
        final_skills = sorted([s.title() for s in unique_skills_dict.values()])

        return jsonify({"skills": final_skills})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An error occurred while fetching skills"}), 500


# --- 2. Analyze Skill Gap Route ---
@skill_gap_bp.route('/skill-gap/analyze', methods=['POST'])
def analyze_skill_gap():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except:
        return jsonify({"error": "Unauthorized"}), 401

    req_data = request.get_json()
    current_skills = req_data.get('skills', [])
    domain = req_data.get('domain')

    if not domain: return jsonify({"error": "Domain is required"}), 400
    if not groq_model: return jsonify({"error": "AI Model not available"}), 503

    db = get_db()
    try:
        # Step 1: Fetch completed roadmap topics (Replacing complex SQL JOIN)
        # Find all completed progress markers for this domain
        progress_cursor = db.user_roadmap_progress.find({
            "user_id": user_id, 
            "is_completed": True
        })

        completed_roadmap_topics = []
        for prog in progress_cursor:
            # roadmap_id is stored as a string or ObjectId depending on your generation logic
            roadmap = db.roadmaps.find_one({"_id": ObjectId(prog['roadmap_id']), "domain": domain})
            if roadmap:
                try:
                    # Direct Python indexing into the BSON object
                    title = roadmap['roadmap'][prog['stage_index']]['steps'][prog['step_index']]['title']
                    completed_roadmap_topics.append(title)
                except (KeyError, IndexError):
                    continue

        # Step 2: AI Prompt (Prompt text remains identical to yours)
        current_skills_str = ', '.join(map(str, current_skills)) if current_skills else "None listed"
        completed_topics_str = ', '.join(completed_roadmap_topics) if completed_roadmap_topics else "None yet"

        prompt = f"""
        You are an expert career counselor analyzing a user's skills for the '{domain}' career path in India's current tech market.

        User's Profile:
        - Stated Skills (from profile/resume): {current_skills_str}
        - Completed Learning Topics (from roadmap): {completed_topics_str}

        Your Task:
        1. Identify a comprehensive list of essential skills for an entry-level '{domain}' role.
        2. Compare these essential skills against the user's 'Stated Skills' AND 'Completed Learning Topics'. Determine which essential skills the user is still 'missing'. Aim for a reasonably detailed list (e.g., 5-10 skills if applicable).
        3. Determine which essential skills the user has likely 'acquired' based *ONLY* on the list of 'Completed Learning Topics'. List the relevant skills implied by these completed topics.
        4. Provide several detailed and actionable 'recommendations' (e.g., 3-5 suggestions) for learning the most important missing skills.

        Response Format:
        Your response MUST be a valid JSON object with exactly three keys: "missing_skills", "acquired_skills", and "recommendations".
        - "missing_skills": A list of strings (essential skill names the user still needs, considering BOTH inputs).
        - "acquired_skills": A list of strings (essential skill names the user likely possesses *based ONLY on the Completed Learning Topics*).
        - "recommendations": A list of strings (3-5 detailed, actionable learning suggestions for the missing skills).

        Example (If Completed Topics were 'HTML Basics', 'CSS Fundamentals', 'Intro to JavaScript'):
        {{
          "missing_skills": ["React", "Node.js", "REST APIs", "Git", "Databases (e.g., SQL or NoSQL)"],
          "acquired_skills": ["HTML", "CSS", "JavaScript Fundamentals"],
          "recommendations": [
            "Start learning React with the official tutorial or a comprehensive course on Udemy/Coursera.",
            "Set up a basic Node.js server with Express to understand backend concepts.",
            "Learn about RESTful APIs and how frontend and backend communicate.",
            "Practice Git version control for all your projects using GitHub."
          ]
        }}
        """

        response = groq_model.generate_content(prompt)
        cleaned_json = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        analysis_result = json.loads(cleaned_json)

        # Step 3: Save results (upsert replaces ON DUPLICATE KEY UPDATE)
        db.skill_gap_analysis.update_one(
            {"user_id": user_id, "interested_domain": domain},
            {
                "$set": {
                    "current_skills": current_skills,
                    "missing_skills": analysis_result.get("missing_skills", []),
                    "acquired_skills": analysis_result.get("acquired_skills", []),
                    "recommended_courses": analysis_result.get("recommendations", []),
                    "created_at": datetime.now()
                }
            },
            upsert=True
        )

        return jsonify({
            "interested_domain": domain,
            "missing_skills": analysis_result.get("missing_skills", []),
            "acquired_skills": analysis_result.get("acquired_skills", []),
            "recommendations": analysis_result.get("recommendations", [])
        })

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Analysis failed"}), 500


# --- 3. Get Latest Analysis Route ---
@skill_gap_bp.route('/skill-gap/latest', methods=['GET'])
def get_latest_analysis():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    domain_filter = request.args.get('domain')
    db = get_db()
    try:
        query = {"user_id": user_id}
        if domain_filter: query["interested_domain"] = domain_filter

        # find_one with sort -1 replaces ORDER BY created_at DESC LIMIT 1
        latest = db.skill_gap_analysis.find_one(query, sort=[("created_at", -1)])

        if not latest:
            return jsonify({"analysis": None, "message": "No analysis found."}), 200

        return jsonify({
            "analysis": {
                "interested_domain": latest.get('interested_domain'),
                "missing_skills": latest.get('missing_skills', []),
                "acquired_skills": latest.get('acquired_skills', []),
                "recommendations": latest.get('recommended_courses', []),
                "created_at": latest['created_at'].isoformat() if latest.get('created_at') else None
            }
        }), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# --- 4. Get Last Domain Route ---
@skill_gap_bp.route('/skill-gap/last-domain', methods=['GET'])
def get_last_analysis_domain():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        # Try to get most recent analysis domain
        last_analysis = db.skill_gap_analysis.find_one({"user_id": user_id}, sort=[("created_at", -1)])
        if last_analysis and last_analysis.get('interested_domain'):
            return jsonify({"last_domain": last_analysis['interested_domain']}), 200

        # Fallback to user_details primary domain
        details = db.user_details.find_one({"user_id": user_id})
        primary_domain = None
        if details and details.get('domain'):
            primary_domain = details['domain'][0] if isinstance(details['domain'], list) else details['domain']

        return jsonify({"last_domain": primary_domain}), 200
    except:
        return jsonify({"error": "Fetch failed"}), 500


# --- 5. Skill Gap History (Chart Data) ---
@skill_gap_bp.route('/skill-gap/history', methods=['GET'])
def get_skill_gap_history():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    domain_filter = request.args.get('domain')
    if not domain_filter: return jsonify({"error": "Domain required"}), 400

    db = get_db()
    try:
        # ORDER BY created_at ASC for the chart's X-axis
        history_cursor = db.skill_gap_analysis.find(
            {"user_id": user_id, "interested_domain": domain_filter},
            {"created_at": 1, "missing_skills": 1}
        ).sort("created_at", 1)
        
        chart_data = []
        for record in history_cursor:
            missing_list = record.get('missing_skills', [])
            chart_data.append({
                "date": record['created_at'].strftime('%d %b %Y'),
                "count": len(missing_list)
            })
        
        return jsonify(chart_data), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500
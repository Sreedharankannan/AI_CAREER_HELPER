from flask import Blueprint, request, jsonify
import jwt
import json
import re, traceback
from datetime import datetime
from bson import ObjectId  # Crucial for MongoDB ID lookups
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model

try:
    from routes.news_feed import clear_news_cache
except ImportError:
    clear_news_cache = None

roadmap_bp = Blueprint('roadmap', __name__)

# --- Helper: Calculate completion percentage ---
def _get_roadmap_completion(user_id, roadmap_id, roadmap_data, db):
    """Calculates the completion percentage for a given roadmap in MongoDB."""
    total_steps = 0
    # roadmap_data is already a dictionary in MongoDB
    roadmap_list = roadmap_data.get('roadmap', [])
    
    for stage in roadmap_list:
        total_steps += len(stage.get('steps', []))

    if total_steps == 0:
        return 0 

    try:
        # Count completed steps for this specific user and roadmap
        completed_count = db.user_roadmap_progress.count_documents({
            "user_id": user_id, 
            "roadmap_id": str(roadmap_id), 
            "is_completed": True
        })
        
        return round((completed_count / total_steps) * 100)
    except Exception as e:
        print(f"Error calculating completion: {e}")
        return 0

# --- Helper: Apply progress to a roadmap ---
def _apply_progress_to_roadmap(user_id, roadmap_id, roadmap_data, db): 
    """
    Fetches user's progress and merges it into the roadmap structure.
    Ensures the first step is unlocked if no progress exists.
    """
    roadmap_list = roadmap_data.get('roadmap', [])
    
    # Fetch all progress entries for this roadmap
    progress_cursor = db.user_roadmap_progress.find({
        "user_id": user_id, 
        "roadmap_id": str(roadmap_id)
    })
    
    all_progress = {}
    for p in progress_cursor:
        key = f"{p['stage_index']}-{p['step_index']}"
        all_progress[key] = p

    overall_progress_exists = len(all_progress) > 0
    is_first_step = True

    for stage_idx, stage in enumerate(roadmap_list):
        for step_idx, step in enumerate(stage.get('steps', [])):
            key = f"{stage_idx}-{step_idx}"
            progress = all_progress.get(key)

            if progress:
                step['is_unlocked'] = bool(progress.get('is_unlocked'))
                step['is_completed'] = bool(progress.get('is_completed'))
                step['test_score'] = progress.get('test_score')
            else:
                step['is_unlocked'] = False
                step['is_completed'] = False
                step['test_score'] = None
            
            # Initial Unlock Logic: Unlock 0-0 if nothing exists
            if is_first_step and not overall_progress_exists:
                step['is_unlocked'] = True
                db.user_roadmap_progress.update_one(
                    {"user_id": user_id, "roadmap_id": str(roadmap_id), "stage_index": stage_idx, "step_index": step_idx},
                    {"$set": {"is_unlocked": True, "is_completed": False}},
                    upsert=True
                )
            
            is_first_step = False
    
    return {
        "id": str(roadmap_id),
        "roadmap": roadmap_list
    }


# --- Route: /generate-roadmap ---
@roadmap_bp.route('/generate-roadmap', methods=['POST'])
def generate_roadmap():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401

    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Invalid session."}), 401

    req_data = request.get_json()
    domain = req_data.get('domain')
    is_personalized = req_data.get('is_personalized', False)
    
    if not domain: return jsonify({"error": "Domain is required."}), 400

    db = get_db()
    try:
        # 1. Check if roadmap exists for this domain
        existing = db.roadmaps.find_one({"user_id": user_id, "domain": domain})
        if existing:
            return jsonify(_apply_progress_to_roadmap(user_id, existing['_id'], existing, db)), 200

        # 2. Check 2-roadmap limit
        if db.roadmaps.count_documents({"user_id": user_id}) >= 2:
            return jsonify({"error": "You can only have 2 active roadmaps at a time."}), 403
        
        # 3. Handle Personalization (Fetch Skills)
        user_skills = []
        if is_personalized:
            # Fetch from user_details
            ud = db.user_details.find_one({"user_id": user_id})
            if ud and ud.get('skills'): user_skills.extend(ud['skills'])
            # Fetch from extracted
            ed = db.extract_skills.find_one({"user_id": user_id})
            if ed and ed.get('skills'): user_skills.extend(ed['skills'])
            
            user_skills = sorted(list(set([str(s).lower() for s in user_skills if s])))

        # 4. Generate via Groq
        pers_msg = f"""
            This is a PERSONALIZED roadmap. The user already has the following skills: {user_skills}.
            Your task is to create a roadmap that FOCUSES ON THE GAPS.
            - You MUST skip introductory steps for skills the user already has (e.g., if they know 'Python', skip 'Introduction to Python').
            - Start the roadmap at the next logical step.
            - If they have foundational skills, make the "Foundations" stage smaller or skip it.
            """ if is_personalized else "This is a GENERAL roadmap. Assume the user is a beginner and start from the fundamentals."
        prompt = f"""
        You are a senior technical curriculum designer who creates world-class learning roadmaps similar to those found on roadmap.sh.
        Your task is to generate a detailed, step-by-step learning roadmap for an aspiring '{domain}'.

        {pers_msg}

        RULES FOR THE ROADMAP:
        1.  **Structure:** The roadmap must be broken down into logical stages (e.g., "Foundations", "Core Concepts", "Advanced Topics").
        2.  **Content:** Each stage must contain a list of specific, actionable learning steps.
        3.  **JSON Format:** Your response MUST be a valid JSON object. The root object should have one key: "roadmap". The value of "roadmap" is a list of stage objects.

        Each "stage" object MUST have:
        - "stage_title": (string) The name of the stage.
        - "steps": (list) A list of step objects.

        Each "step" object within a stage MUST have:
        - "title": (string) The name of the skill or concept.
        - "description": (string) A brief, one-sentence explanation of why this step is important.
        - "study_links": (list) A list of 2-3 resource objects.

        Each "study_link" object MUST have:
        - "title": (string) The name of the resource (e.g., "MDN Documentation", "freeCodeCamp Video").
        - "type": (string) The type of resource. Must be one of: ["Documentation", "Video", "Article", "Book", "Project", "Interactive Course"].
        - "url": (string) A valid, real, publicly accessible URL to the resource. Do NOT use placeholder links.

        EXAMPLE JSON STRUCTURE:
        {{
          "roadmap": [
            {{
              "stage_title": "Stage 1: The Foundations",
              "steps": [
                {{
                  "title": "Learn HTML Basics",
                  "description": "Understand the fundamental structure of all web pages.",
                  "study_links": [
                    {{
                        "title": "HTML Introduction - W3Schools",
                        "type": "Interactive Course",
                        "url": "https://www.w3schools.com/html/html_intro.asp"
                    }},
                    {{
                        "title": "HTML Crash Course - Traversy Media",
                        "type": "Video",
                        "url": "https://www.youtube.com/watch?v=UB1O30fR-EE"
                    }}
                  ]
                }}
              ]
            }}
          ]
        }}
        
        Generate ONLY the valid JSON object.
        """
        
        response = groq_model.generate_content(prompt)
        cleaned_json = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        roadmap_data = json.loads(cleaned_json)

        # 5. Save to MongoDB
        new_roadmap = {
            "user_id": user_id,
            "domain": domain,
            "roadmap": roadmap_data['roadmap'],
            "is_personalized": is_personalized,
            "created_at": datetime.now()
        }
        result = db.roadmaps.insert_one(new_roadmap)
        roadmap_id = result.inserted_id

        if clear_news_cache: clear_news_cache(user_id)

        return jsonify(_apply_progress_to_roadmap(user_id, roadmap_id, roadmap_data, db)), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Internal server error."}), 500


# --- Route: /get-user-roadmap ---
@roadmap_bp.route('/get-user-roadmap', methods=['GET'])
def get_user_roadmap():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    domain = request.args.get('domain')
    db = get_db()
    try:
        roadmap_record = db.roadmaps.find_one({"user_id": user_id, "domain": domain})
        if not roadmap_record:
            return jsonify({"roadmap": None}), 200

        return jsonify(_apply_progress_to_roadmap(user_id, roadmap_record['_id'], roadmap_record, db)), 200
    except Exception as e:
        return jsonify({"error": "Failed to fetch roadmap."}), 500


# --- Route: /get-all-active-roadmaps ---
@roadmap_bp.route('/get-all-active-roadmaps', methods=['GET'])
def get_all_active_roadmaps():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        all_roadmaps = db.roadmaps.find({"user_id": user_id}).sort("created_at", -1)
        
        summaries = []
        for r in all_roadmaps:
            completion = _get_roadmap_completion(user_id, r['_id'], r, db)
            summaries.append({
                "id": str(r['_id']),
                "domain": r['domain'],
                "completion_percentage": completion,
                "is_personalized": r.get('is_personalized', False)
            })

        return jsonify(summaries), 200
    except Exception as e:
        return jsonify({"error": "Failed to fetch roadmaps."}), 500
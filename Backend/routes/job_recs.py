from flask import Blueprint, request, jsonify
import jwt
import json
import re
import requests
import traceback
import concurrent.futures
from datetime import datetime
from db_config import get_db  # Updated for MongoDB
from config import SECRET_KEY, RAPIDAPI_KEY
from api_config import groq_model 
from bson import ObjectId

job_recs_bp = Blueprint('job_recs', __name__)

# --- JSearch API Configuration ---
JSEARCH_API_URL = "https://jsearch.p.rapidapi.com/search"
JSEARCH_API_HOST = "jsearch.p.rapidapi.com"

@job_recs_bp.route('/get-profile-for-jobs', methods=['GET'])
def get_profile_for_jobs():
    """
    Fetches user's skills and completed courses from MongoDB.
    Replaces SQL Joins and JSON_EXTRACT with direct document lookups.
    """
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except:
        return jsonify({"error": "Invalid or expired session."}), 401

    db = get_db()
    if not db: return jsonify({"error": "Database connection failed."}), 500

    try:
        # 1. Fetch Skills from both collections
        # MongoDB stores these as native lists, so no json.loads() needed
        user_details = db.user_details.find_one({"user_id": user_id})
        manual_skills = user_details.get('skills', []) if user_details else []

        extracted_doc = db.extract_skills.find_one({"user_id": user_id})
        extracted_skills = extracted_doc.get('skills', []) if extracted_doc else []

        # Deduplicate and format skills
        combined_raw = manual_skills + extracted_skills
        unique_skills = sorted(list(set([str(s).strip().title() for s in combined_raw if s])))

        # 2. Fetch Completed Courses (Replacing the SQL JOIN)
        # Find all completed progress records
        progress_cursor = db.user_roadmap_progress.find({
            "user_id": user_id, 
            "is_completed": True
        })

        completed_courses_by_domain = {}
        for prog in progress_cursor:
            # Fetch the actual roadmap to extract the specific step title
            roadmap = db.roadmaps.find_one({"_id": ObjectId(prog['roadmap_id'])})
            if roadmap:
                domain = roadmap.get('domain', 'General')
                try:
                    # Direct Python indexing into the BSON object
                    stage_idx = prog['stage_index']
                    step_idx = prog['step_index']
                    course_title = roadmap['roadmap'][stage_idx]['steps'][step_idx]['title']
                    
                    if domain not in completed_courses_by_domain:
                        completed_courses_by_domain[domain] = []
                    completed_courses_by_domain[domain].append(course_title)
                except (KeyError, IndexError):
                    continue

        return jsonify({ 
            "skills": unique_skills, 
            "completed_courses_by_domain": completed_courses_by_domain 
        }), 200

    except Exception as e:
        print(f"❌ Error fetching profile for jobs: {e}")
        return jsonify({"error": "Internal server error."}), 500


@job_recs_bp.route('/generate-job-query', methods=['POST'])
def generate_job_queries():
    """Uses Groq to generate 2-3 simple BASE search queries."""
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Unauthorized"}), 401

    req_data = request.get_json()
    skills = req_data.get('skills', [])
    completed_courses = req_data.get('completed_courses', {})

    if not skills: return jsonify({"error": "Skills required"}), 400
    if not groq_model: return jsonify({"error": "AI Model not available"}), 503

    try:
        profile_summary = f"Skills: {', '.join(skills)}. Completed Topics: {json.dumps(completed_courses)}"
        prompt = f"""
        You are an AI assistant generating concise BASE search query strings (skill + role ONLY) for a job API.
        User Profile: {profile_summary}

        Task:
        1. Identify the 2 or 3 most relevant potential job roles based on the user's primary skills (e.g., developer, engineer, analyst).
        2. For each role, pick the SINGLE most dominant programming language or core technology associated with it from the user's list.
        3. Create a simple query string for each identified role using ONLY the dominant skill and the role (e.g., "Java developer", "Python data analyst").
        4. Combine these 2-3 simple query strings into a SINGLE LINE, separated by commas.
        5. Strictly AVOID: Location names, "fresher", "junior", additional skills beyond the single dominant one per query, frameworks (unless dominant like React), "OR", "AND", parentheses, quotes within the queries.

        Good Examples Output (single line, comma-separated):
        - Skills: [Java, Python, MySQL, Spring, HTML] -> "Java developer, Python developer"
        - Skills: [HTML, CSS, JavaScript, React, Node.js] -> "React developer, Node.js developer"
        - Skills: [Python, SQL, Pandas, Scikit-learn, Tableau] -> "Python developer, Data analyst Python"

        Bad Examples Output:
        - "Java developer India, Python developer India" (Contains location)
        - "Java developer, Spring developer" (Spring isn't dominant skill here)
        - "Full stack developer Java Python" (Not comma-separated base queries)

        Return ONLY the generated comma-separated simple base query strings on a single line.
        """

        response = groq_model.generate_content(prompt)
        queries = re.sub(r'[`\'"]', '', response.text).strip()
        return jsonify({"base_queries": queries}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def fetch_jobs_from_api(query):
    """Calls JSearch API with 'no_experience' filter."""
    if not RAPIDAPI_KEY: return []
    
    querystring = {
        "query": query.strip(), "page": "1", "num_pages": "1",
        "employment_types": "FULLTIME,INTERN",
        "job_requirements": "no_experience"
    }
    headers = { "x-rapidapi-key": RAPIDAPI_KEY, "x-rapidapi-host": JSEARCH_API_HOST }
    
    try:
        res = requests.get(JSEARCH_API_URL, headers=headers, params=querystring, timeout=12)
        return res.json().get('data', [])
    except:
        return []


@job_recs_bp.route('/search-jobs', methods=['POST'])
def search_jobs_multi_query_location():
    """Runs searches and saves to MongoDB history."""
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    req_data = request.get_json()
    base_queries_str = req_data.get('base_queries')
    locations = req_data.get('locations', ["India"])

    # Concurrent search logic
    base_query_list = [q.strip() for q in base_queries_str.split(',') if q.strip()]
    combined_queries = [f"{bq} {loc}" for bq in base_query_list for loc in locations]

    all_jobs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(fetch_jobs_from_api, q) for q in combined_queries]
        for f in concurrent.futures.as_completed(futures):
            all_jobs.extend(f.result())

    # Deduplication and Formatting
    processed = {}
    for job in all_jobs:
        jid = job.get('job_id')
        if not jid or jid in processed: continue
        
        processed[jid] = {
            "job_id": jid,
            "job_title": job.get('job_title', 'N/A'),
            "company_name": job.get('employer_name', 'N/A'),
            "location": job.get('job_city', 'Remote'),
            "job_url": job.get('job_apply_link'),
            "source": job.get('job_publisher'),
            "estimated_salary_lpa": "Not specified",
            "recommendation_reason": "Matched via verified skills"
        }

    final_list = list(processed.values())

    # --- Save to MongoDB History ---
    if user_id and final_list:
        db.job_recommendation_history.insert_one({
            "user_id": user_id,
            "base_queries": base_queries_str,
            "locations": locations, # Saved as native list
            "recommendations": final_list, # Saved as native list of dicts
            "created_at": datetime.now()
        })

    return jsonify({"jobs": final_list}), 200


@job_recs_bp.route('/job-history/latest', methods=['GET'])
def get_latest_job_history():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    latest = db.job_recommendation_history.find_one(
        {"user_id": user_id}, sort=[("created_at", -1)]
    )
    
    if not latest: return jsonify({"latest_recommendation": None}), 200

    latest['_id'] = str(latest['_id'])
    latest['created_at'] = latest['created_at'].strftime('%d %b %Y, %I:%M %p')
    return jsonify({"latest_recommendation": latest}), 200


@job_recs_bp.route('/job-history', methods=['GET'])
def get_all_job_history():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    history = db.job_recommendation_history.find({"user_id": user_id}).sort("created_at", -1).limit(20)
    
    output = []
    for item in history:
        item['_id'] = str(item['_id'])
        item['created_at'] = item['created_at'].strftime('%d %b %Y, %I:%M %p')
        output.append(item)

    return jsonify({"history": output}), 200
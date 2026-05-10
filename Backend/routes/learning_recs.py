from flask import Blueprint, request, jsonify
import jwt
import json, traceback
import re
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model
from datetime import datetime

learning_recs_bp = Blueprint('learning_recs', __name__)

def _generate_and_save_recommendations(user_id, db):
    """
    Helper function to generate, save, and return new learning recommendations via MongoDB.
    """
    # 1. Fetch context from MongoDB collections
    details_row = db.user_details.find_one({"user_id": user_id})
    skills_row = db.extract_skills.find_one({"user_id": user_id})
    resume_row = db.extracted_resume_text.find_one({"user_id": user_id})

    known_degree = details_row.get('degree') if details_row else None
    known_stream = details_row.get('stream') if details_row else None
    resume_text = resume_row.get('extracted_text') if resume_row else None

    # MongoDB stores lists natively - no loads() needed
    skills_list = []
    if skills_row and skills_row.get('skills'):
        skills_list = skills_row['skills']
    elif details_row and details_row.get('skills'):
        skills_list = details_row['skills']

    # Ensure we have data
    if not known_degree and not known_stream and not resume_text:
        return {"error": "Please update your profile or upload a resume first."}, 404
    
    if not groq_model:
        return {"error": "AI Model is not available."}, 503

    # --- AI Prompt (Kept same as original as it was well-engineered) ---
    prompt = f"""
    You are an expert AI career advisor. Your task is to analyze a student's profile and provide personalized learning recommendations.

    Here is the student's data:
    1.  **Known Degree:** "{known_degree or 'N/A'}"
    2.  **Known Stream:** "{known_stream or 'N/A'}"
    3.  **Known Skills:** {json.dumps(skills_list)}
    4.  **Full Resume Text:** "{resume_text or 'No resume text available'}"

    Your multi-step task:

    **Step 1: Determine Profile.**
    - First, determine the student's degree and stream.
    - If 'Known Degree' and 'Known Stream' are present and not 'N/A', use them.
    - If they are 'N/A', you MUST infer the degree (e.g., "B.Tech", "BSc") and stream (e.g., "Computer Science", "Electronics") from the 'Full Resume Text'.
    - If no text is available and no details are set, use "Unknown" for both.

    **Step 2: Analyze Context.**
    - Analyze the 'Known Skills' list AND the 'Full Resume Text'.
    - Identify key technologies, projects, and programming languages the user is comfortable with.
    - Look for gaps. For example:
        - If they list 'React' and 'Node.js' but no database, recommend 'SQL' or 'MongoDB'.
        - If they list 'Python' and 'Flask' projects, recommend 'Docker' or 'REST API Design'.
        - If their resume shows only beginner projects, recommend a more complex project.

    **Step 3: Generate Recommendations.**
    - Based on the *complete profile* (inferred degree/stream + skills + projects), generate 3-4 specific, actionable learning recommendations.
    - These recommendations must be the *next logical step* for someone with their *exact* profile, not generic beginner advice (unless they are clearly a beginner).

    **Step 4: Format the Output.**
    - Return a SINGLE valid JSON object.
    - The JSON MUST have three keys: "degree", "stream", and "recommendations".
    - "degree" and "stream" should be the values you determined in Step 1.
    - "recommendations" must be a list of objects.
    - FOR EACH object in the "recommendations" list, you MUST include ALL EIGHT of the following string keys: "topic", "skills_to_learn" (as a comma-separated string or list), "current_scope", "future_scope", "getting_started", "estimated_time", "project_idea", and "interview_question".
    - Do NOT omit any of the 8 keys from any recommendation object.

    Example of a single recommendation object:
    {{
      "topic": "Containerization with Docker",
      "skills_to_learn": "Dockerfile, Docker Compose, Image Registry",
      "current_scope": "Highly in-demand for backend development to ensure consistent environments.",
      "future_scope": "Essential for microservices, cloud deployment, and DevOps roles.",
      "getting_started": "Start by containerizing your existing Flask application with a Dockerfile.",
      "estimated_time": "1-2 weeks",
      "project_idea": "Create a multi-container app using Docker Compose with your Flask API and a database.",
      "interview_question": "What is the difference between a Docker image and a Docker container?"
    }}

    Generate the full JSON response now. Do NOT include ```json markdown.
    """

    try:
        print(f"⏳ Calling Groq for SMART recommendations: {user_id}")
        response = groq_model.generate_content(prompt)
        cleaned_text = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        data = json.loads(cleaned_text)
        
        # Validation and formatting
        validated_recs = []
        for item in data.get("recommendations", []):
            if isinstance(item, dict) and all(k in item for k in ["topic", "project_idea"]):
                if isinstance(item["skills_to_learn"], list):
                    item["skills_to_learn"] = ", ".join(item["skills_to_learn"])
                validated_recs.append(item)

        if not validated_recs:
             raise ValueError("AI returned malformed recommendations.")

        # 2. Save to MongoDB (Replacing INSERT ... ON DUPLICATE KEY UPDATE)
        db.learning_recommendations.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "degree": data.get("degree", known_degree),
                    "stream": data.get("stream", known_stream),
                    "recommendations": validated_recs,
                    "generated_at": datetime.now()
                }
            },
            upsert=True
        )
        
        return {
            "degree": data.get("degree", known_degree),
            "stream": data.get("stream", known_stream),
            "recommendations": validated_recs
        }, 200

    except Exception as e:
        print(f"❌ AI Rec Error: {e}")
        return {"error": "Failed to generate recommendations."}, 500

@learning_recs_bp.route('/learning-recommendations', methods=['GET'])
def get_learning_recommendations():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Invalid session."}), 401

    db = get_db()
    try:
        # Check for existing recommendations in MongoDB
        existing = db.learning_recommendations.find_one({"user_id": user_id})
        
        if existing and existing.get('recommendations'):
            return jsonify({
                "degree": existing.get('degree'),
                "stream": existing.get('stream'),
                "recommendations": existing['recommendations'] # Already a list!
            }), 200
        
        # If none exist, generate new ones
        response, status_code = _generate_and_save_recommendations(user_id, db)
        return jsonify(response), status_code

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@learning_recs_bp.route('/learning-recommendations/generate', methods=['POST'])
def generate_new_learning_recommendations():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Invalid session."}), 401

    db = get_db()
    response, status_code = _generate_and_save_recommendations(user_id, db)
    return jsonify(response), status_code

@learning_recs_bp.route('/learning-recommendations/latest', methods=['GET'])
def get_latest_recommendations_summary():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Invalid session."}), 401

    db = get_db()
    try:
        # SQL ORDER BY DESC LIMIT 1 replacement
        latest = db.learning_recommendations.find_one(
            {"user_id": user_id},
            sort=[("generated_at", -1)]
        )

        if not latest or not latest.get('recommendations'):
            return jsonify({"message": "No recommendations found."}), 200

        # Extract topics for the dashboard summary
        topics = [rec.get('topic', 'N/A') for rec in latest['recommendations']]
        return jsonify({"recommendations_summary": {"topics": topics}}), 200

    except Exception as e:
        return jsonify({"error": "An internal server error occurred."}), 500
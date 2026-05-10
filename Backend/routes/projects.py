from flask import Blueprint, request, jsonify
import jwt
import json
import re
import traceback
from datetime import datetime
from bson import ObjectId
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model

projects_bp = Blueprint('projects', __name__)

def get_user_id(token):
    """Helper to decode JWT and return user_id string."""
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return data["user_id"]
    except:
        return None

def get_user_projects_internal(user_id, db):
    """Helper to fetch projects from MongoDB and format them for the UI."""
    try:
        # Find all projects for this user, sorted by newest first
        rows = db.generated_projects.find({"user_id": user_id}).sort("created_at", -1)
        
        projects = []
        for row in rows:
            # MongoDB stores dicts natively, so row['project_data'] is already a dict
            p_data = row.get('project_data', {})
            p_data['id'] = str(row['_id']) # Convert ObjectId to string for JSON
            p_data['date'] = row['created_at'].strftime('%d %b %Y') if row.get('created_at') else "N/A"
            projects.append(p_data)
            
        return jsonify(projects), 200
    except Exception as e:
        print(f"❌ Error in helper: {e}")
        return jsonify({"error": "Failed to fetch project list."}), 500

@projects_bp.route('/generate-project', methods=['POST'])
def generate_project():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    if not db: return jsonify({"error": "Database connection failed."}), 500

    try:
        # 1. Get User Context from MongoDB (Replacing SQL SELECT)
        user_details = db.user_details.find_one({"user_id": user_id})
        
        # MongoDB returns lists/dicts directly - no manual json.loads() needed
        skills_data = user_details.get('skills', []) if user_details else []
        user_skills = ", ".join(skills_data) if isinstance(skills_data, list) else "General Programming"
        
        domain_data = user_details.get('domain', []) if user_details else []
        user_domain = domain_data[0] if isinstance(domain_data, list) and len(domain_data) > 0 else "Software Engineer"

        # 2. AI Prompt (Same logic as original)
        prompt = f"""
        You are a Senior Tech Lead assigning a practice project to a junior developer.
        
        **Developer Profile:**
        - Role: {user_domain}
        - Current Skills: {user_skills}

        **Your Task:**
        Generate a unique, practical, and impressive "Mini-Project" idea that uses their specific skills.
        Do NOT suggest generic To-Do lists or Calculators. Suggest something that solves a real problem or looks good on a resume.

        **Output Format:**
        Return ONLY a valid JSON object with this structure:
        {{
            "title": "Project Name (e.g., Sentiment Analysis Dashboard)",
            "difficulty": "Beginner/Intermediate/Advanced",
            "description": "A 2-sentence summary of what the app does.",
            "tech_stack": ["Python", "Flask", "NLTK"],
            "steps": [
                "Step 1: Scrape data from...",
                "Step 2: Clean the data using...",
                "Step 3: Build the API..."
            ],
            "bonus_challenge": "Deploy to Render or add User Auth."
        }}
        """

        print(f"⏳ Generating project for user {user_id}...")
        response = groq_model.generate_content(prompt)
        cleaned_text = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        project_json = json.loads(cleaned_text)

        # 3. Save to MongoDB (Replacing SQL INSERT)
        db.generated_projects.insert_one({
            "user_id": user_id,
            "domain": user_domain,
            "project_data": project_json, # Saved as a native dictionary
            "created_at": datetime.now()
        })
        
        # Return the new list of projects
        return get_user_projects_internal(user_id, db)

    except Exception as e:
        print(f"❌ Error generating project: {e}")
        traceback.print_exc()
        return jsonify({"error": "Failed to generate project."}), 500

@projects_bp.route('/get-projects', methods=['GET'])
def get_projects():
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    if not user_id: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    return get_user_projects_internal(user_id, db)
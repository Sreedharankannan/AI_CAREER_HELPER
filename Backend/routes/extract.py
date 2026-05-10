from flask import Blueprint, request, jsonify
import os
import re
import jwt
import datetime
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model

extract_bp = Blueprint('extract', __name__)

@extract_bp.route('/extract-skills', methods=['POST'])
def extract_and_store_skills():
    """
    Extracts technical skills from a user's resume using Groq API
    and stores them as a native list in MongoDB.
    """
    # --- Step 1: Identify User ---
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Authentication required."}), 401

    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except:
        return jsonify({"error": "Invalid or expired session."}), 401

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500

    try:
        # --- Step 2: Get extracted resume path from user_details ---
        # SQL SELECT replacement
        user_details = db.user_details.find_one({"user_id": user_id})

        if not user_details or not user_details.get('extracted_path'):
            return jsonify({"error": "No resume found. Please upload one first."}), 404

        # --- Step 3: Read the file content ---
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        file_path = os.path.join(base_dir, user_details['extracted_path'])

        if not os.path.exists(file_path):
            return jsonify({"error": "Extracted resume file not found on server."}), 404

        with open(file_path, 'r', encoding='utf-8') as f:
            resume_content = f.read()

        # --- Step 4: Use Groq API to extract skills ---
        if not groq_model:
            return jsonify({"error": "AI Model is not available."}), 503

        prompt = f"""
        Analyze the following resume text and extract all technical skills.
        Focus on programming languages, frameworks, libraries, databases, cloud technologies, and software tools.
        Return the skills as a single, comma-separated string. Do not include any explanation or introductory text.
        
        Example output: Python, React, Node.js, Express, MongoDB, Docker, AWS, Git, Figma

        Resume Text:
        {resume_content[:3000]} 
        """

        response = groq_model.generate_content(prompt)
        
        # Clean up response
        skills_text = re.sub(r'```.*?```', '', response.text, flags=re.DOTALL).strip()
        skills_list = [skill.strip() for skill in skills_text.split(',') if skill.strip()]

        if not skills_list:
            return jsonify({"message": "No technical skills identified."}), 200

        # --- Step 5: Update extract_skills Collection ---
        # In MongoDB, update_one with upsert=True replaces DELETE + INSERT
        db.extract_skills.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "skills": skills_list,  # Saved as a real list, not a string!
                    "extracted_at": datetime.datetime.now()
                }
            },
            upsert=True
        )

        return jsonify({
            "success": True,
            "message": f"Successfully extracted {len(skills_list)} skills.",
            "extracted_skills": skills_list
        }), 200

    except Exception as e:
        print(f"❌ Error during skill extraction: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500
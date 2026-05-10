from flask import Blueprint, request, jsonify
import jwt
import traceback
from db_config import get_db  # Updated import
from config import SECRET_KEY
from api_config import groq_model 
from bson import ObjectId  # Needed to query by MongoDB ID

ai_helpers_bp = Blueprint('ai_helpers', __name__)

@ai_helpers_bp.route('/generate-cover-letter', methods=['POST'])
def generate_cover_letter():
    """
    Generates a cover letter by combining user data from MongoDB with job data.
    """
    token = request.cookies.get("token")
    if not token: 
        return jsonify({"error": "Authentication required."}), 401
    
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"] # This is the string ID
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
        return jsonify({"error": "Invalid or expired session."}), 401

    job_data = request.get_json()
    if not job_data or not job_data.get('job_id'):
        return jsonify({"error": "Invalid job data provided."}), 400

    if not groq_model:
        return jsonify({"error": "AI Cover Letter feature is not configured."}), 503

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500
    
    try:
        # --- 1. Fetch all user data from MongoDB ---
        
        # Get basic Auth Info (Name)
        # We use ObjectId(user_id) because '_id' is stored as an object in MongoDB
        user_auth = db.users_auth.find_one({"_id": ObjectId(user_id)})
        user_name = user_auth.get('full_name', 'the applicant') if user_auth else 'the applicant'

        # Get User Profile Details (Degree/Stream)
        user_details = db.user_details.find_one({"user_id": user_id})
        user_degree = user_details.get('degree', 'their education') if user_details else 'their education'
        user_stream = user_details.get('stream', '') if user_details else ''

        # Get Skills List
        # Note: In MongoDB, we store 'skills' as a native list, so no json.loads() is needed!
        skills_row = db.extract_skills.find_one({"user_id": user_id})
        user_skills_list = skills_row.get('skills', []) if skills_row else []

        # Get Full Resume Text for context
        resume_row = db.extracted_resume_text.find_one({"user_id": user_id})
        resume_text = resume_row.get('extracted_text', 'No resume on file.') if resume_row else 'No resume on file.'

        # --- 2. Create the AI Prompt ---
        prompt = f"""
        You are a professional career coach. A user named {user_name} is applying for a job.
        
        USER'S PROFILE:
        - Name: {user_name}
        - Degree: {user_degree} in {user_stream}
        - Key Skills: {", ".join(user_skills_list)}
        - Full Resume Context (for your reference): {resume_text[:2000]}

        THE JOB THEY ARE APPLYING FOR:
        - Job Title: {job_data.get('job_title')}
        - Company: {job_data.get('company_name')}
        - Location: {job_data.get('location')}

        YOUR TASK:
        Write a concise, professional, and enthusiastic 3-paragraph cover letter for {user_name}.
        1. In the first paragraph, introduce the user and state their excitement for the {job_data.get('job_title')} role at {job_data.get('company_name')}.
        2. In the second paragraph, look at the USER'S PROFILE and find 2-3 of their qualifications that directly match the job title.
        3. In the third paragraph, express strong interest in the company and conclude with a call to action.
        
        Return ONLY the plain text of the cover letter. 
        Start with "Dear Hiring Manager,".
        """

        # --- 3. Call Groq and return response ---
        print(f"⏳ Calling Groq API to generate cover letter for user {user_id}")
        
        response = groq_model.generate_content(prompt)
        cover_letter_text = response.text.strip()
        
        return jsonify({"cover_letter_text": cover_letter_text}), 200

    except Exception as e:
        print(f"❌ Error generating cover letter: {e}")
        traceback.print_exc()
        return jsonify({"error": "An internal server error occurred."}), 500
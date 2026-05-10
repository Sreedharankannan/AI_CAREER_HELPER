import os
import re
from db_config import get_db  # Updated to MongoDB get_db
from api_config import groq_model
import traceback
from datetime import datetime

def trigger_skill_extraction(user_id):
    """
    Reads a user's resume text from MongoDB, uses Groq to extract core skills,
    and saves them as a native list in the extract_skills collection.
    """
    print(f"--- [Skill Extractor] Starting skill extraction for user_id: {user_id} ---")
    
    db = get_db()
    if not db:
        print(f"❌ DB connection failed for user_id: {user_id}. Aborting.")
        return

    try:
        # Step 1: Fetch the extracted resume text from MongoDB
        # SQL SELECT replacement
        resume_record = db.extracted_resume_text.find_one({"user_id": user_id})

        if not resume_record or not resume_record.get('extracted_text'):
            print(f"✅ [Skill Extractor] No resume text found for user_id: {user_id}. Skipping.")
            return
        
        resume_content = resume_record['extracted_text']
        
        if not resume_content.strip():
            print(f"✅ Resume for user_id: {user_id} is empty. Skipping.")
            return

        if not groq_model:
            print("❌ Groq Model not available. Aborting.")
            return

        # --- AI Prompt (Kept exactly as your well-engineered version) ---
        prompt = f"""
        You are an expert technical recruiter analyzing a resume for an entry-level developer role.
        Your task is to identify and extract **only the core, hands-on programming languages and fundamental database/web technologies**.

        **Instructions:**
        1.  Scan the resume text provided below.
        2.  Identify the main programming languages (e.g., Java, Python).
        3.  Identify fundamental web technologies (e.g., HTML, CSS).
        4.  Identify core database technologies (e.g., MYSQL).
        5.  **You MUST IGNORE the following:**
            - Company or brand names (e.g., Salesforce, L&T).
            - Software tools or IDEs (e.g., VSCode, Eclipse, GitHub).
            - Specific, niche frameworks unless they are fundamental (e.g., ignore LWC).
            - Broad concepts (e.g., IoT, NLP, APIs).
        6.  Return the final, focused list of skills as a single, comma-separated string.
        7.  Do not include any introductory text or explanations.

        **Example output based on the user's core skills:** Java, Python, MYSQL, HTML, CSS

        **Resume Text to Analyze:**
        ---
        {resume_content}
        ---
        """
        
        # Step 2: Call Groq API
        response = groq_model.generate_content(prompt)
        
        # Step 3: Clean and Parse response
        skills_text = re.sub(r'```(json|python)?|```', '', response.text).strip()
        # Filter for non-empty strings and ensure length > 1
        skills_list = [skill.strip() for skill in skills_text.split(',') if skill.strip() and len(skill.strip()) > 1]

        if not skills_list:
            print(f"✅ AI found no specific skills for user_id: {user_id}.")
            return

        # Step 4: Store in MongoDB (Replacing DELETE + INSERT)
        # update_one with upsert=True is the standard "Overwrite if exists, create if not" method
        db.extract_skills.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "skills": skills_list,  # Saved as a native list! No json.dumps needed.
                    "extracted_at": datetime.now()
                }
            },
            upsert=True
        )
        
        print(f"✅ Successfully extracted and stored {len(skills_list)} skills for user_id: {user_id}.")

    except Exception as e:
        print(f"❌ Error during skill extraction for user_id {user_id}: {e}")
        traceback.print_exc()
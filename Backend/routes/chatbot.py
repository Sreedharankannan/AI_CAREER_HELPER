from flask import Blueprint, request, jsonify
import jwt
import traceback
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model
from bson import ObjectId # Required to query the main user record

chatbot_bp = Blueprint('chatbot', __name__)

@chatbot_bp.route('/chat', methods=['POST'])
def chat_with_ai():
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Authentication required."}), 401
    
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"] # This is the string representation of the ID
    except:
        return jsonify({"error": "Invalid session."}), 401

    req_data = request.get_json()
    user_message = req_data.get('message')
    history = req_data.get('history', []) 

    if not user_message:
        return jsonify({"error": "Message is empty."}), 400

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500
    
    try:
        # 1. Fetch User Auth Context (SQL SELECT replacement)
        # We use ObjectId because '_id' is a special type in MongoDB
        user_auth = db.users_auth.find_one({"_id": ObjectId(user_id)})
        user_name = user_auth.get('full_name', 'Student') if user_auth else "Student"

        # 2. Fetch User Profile Details (Skills and Domain)
        user_details = db.user_details.find_one({"user_id": user_id})
        
        # MongoDB stores lists natively, so no more json.loads()!
        user_domain = "Tech"
        user_skills = "General"

        if user_details:
            # Handle domain (List or String)
            domain_data = user_details.get('domain', "Tech")
            user_domain = ", ".join(domain_data) if isinstance(domain_data, list) else domain_data
            
            # Handle skills (List or String)
            skills_data = user_details.get('skills', "General")
            user_skills = ", ".join(skills_data) if isinstance(skills_data, list) else skills_data

        # 3. Format Conversation History
        history_text = ""
        for msg in history[-6:]: 
            role = "User" if msg.get('sender') == 'user' else "Mentor"
            history_text += f"{role}: {msg.get('text', '')}\n"

        # 4. Construct System Prompt
        system_prompt = f"""
        You are an expert AI Career Mentor for a student named {user_name}.
        
        **User Profile:**
        - Target Domain: {user_domain}
        - Current Skills: {user_skills}
        
        **Your Goal:**
        Help them with technical doubts, career advice, or explaining complex concepts in their domain.
        Be encouraging, concise, and practical. If they ask for code, provide it.
        
        **Conversation History:**
        {history_text}
        
        **Current User Question:**
        {user_message}
        
        **Reply:**
        """

        # 5. Call Groq AI
        response = groq_model.generate_content(system_prompt)
        ai_reply = response.text.strip()
        
        return jsonify({"reply": ai_reply}), 200

    except Exception as e:
        print(f"❌ Chatbot Error: {e}")
        traceback.print_exc()
        return jsonify({"error": "I'm having trouble thinking right now. Try again."}), 500
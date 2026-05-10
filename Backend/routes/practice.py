from flask import Blueprint, request, jsonify
import jwt
import json
import re
import requests
import traceback
import hashlib
from datetime import datetime, timedelta
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from api_config import groq_model
from bson import ObjectId

# Utility for Judge0 Language IDs
try:
    from utils.language_map import get_language_id
except ImportError:
    def get_language_id(lang_name):
        return {"python": 71, "javascript": 63, "java": 62, "sql": 82}.get(lang_name.lower())

practice_bp = Blueprint('practice', __name__)

JUDGE0_API_URL = "https://ce.judge0.com"
QUESTION_CACHE_VALIDITY = timedelta(days=2)

# --- 1. Get Practice Question (MongoDB Cache) ---
@practice_bp.route('/practice/question', methods=['POST'])
def get_practice_question():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Invalid session."}), 401

    req_data = request.get_json()
    skill = req_data.get('skill', '')
    difficulty = req_data.get('difficulty', '')

    if not skill or not difficulty:
        return jsonify({"error": "Skill and difficulty are required."}), 400

    identifier_string = f"{skill.strip().lower()}::{difficulty.strip().lower()}"
    question_identifier = hashlib.sha256(identifier_string.encode('utf-8')).hexdigest()

    db = get_db()
    try:
        # Check MongoDB Cache
        now = datetime.now()
        cache_limit = now - QUESTION_CACHE_VALIDITY
        
        cached = db.generated_practice_questions.find_one({
            "question_identifier": question_identifier,
            "generated_at": {"$gte": cache_limit}
        })

        if cached:
            db.generated_practice_questions.update_one(
                {"_id": cached["_id"]},
                {"$set": {"last_used_at": now}}
            )
            return jsonify(cached['question_data']), 200

        # Generate New via Groq
        is_sql = "sql" in skill.lower() or "mysql" in skill.lower()
        if is_sql:
            prompt = f"""
            You are an expert SQL instructor. Generate ONE SQL question for '{skill}' at '{difficulty}' difficulty.
            Your response MUST be a valid JSON object with keys:
            "title": (string) e.g., "Find Sales Department Employees".
            "description": (string) The problem statement, e.g., "Given the Employees table, select all employees in the 'Sales' department."
            "setup_script": (string) The SQL `CREATE TABLE...` and `INSERT INTO...` statements needed to create the sample data.
            "solution_query": (string) The correct solution, e.g., "SELECT * FROM Employees WHERE Department = 'Sales';"
            "examples": (list) A list with ONE object: {{"input": "Employees Table:\n| ID | Name | Dept | Salary |\n|...|", "output": "Result:\n| ID | Name | Dept | Salary |\n|...|" }}

            Generate the JSON object now. Do NOT include ```json markdown.
            """
        else:
            prompt = f"""
            You are an expert programming instructor. Generate ONE coding question
            suitable for practicing the skill '{skill}' at a '{difficulty}' difficulty level.
            Your response MUST be a valid JSON object with keys:
            "title", "description", "examples" (list of {{"input": "...", "output": "..."}}),
            "constraints" (string, can be empty), "default_stdin" (string, can be empty).
            Generate the JSON object now. Do NOT include ```json markdown.
            """
        
        response = groq_model.generate_content(prompt)
        cleaned_json = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        question_data = json.loads(cleaned_json)

        # Store in MongoDB (upsert replaces ON DUPLICATE KEY UPDATE)
        db.generated_practice_questions.update_one(
            {"question_identifier": question_identifier},
            {"$set": {
                "question_data": question_data,
                "generated_at": now,
                "last_used_at": now
            }},
            upsert=True
        )
        return jsonify(question_data), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Internal server error"}), 500


# --- 2. Run Practice Code (Judge0) ---
@practice_bp.route('/practice/run', methods=['POST'])
def run_practice_code():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    
    req_data = request.get_json()
    language_id = get_language_id(req_data.get('language'))
    
    if not language_id:
        return jsonify({"error": "Unsupported language."}), 400

    payload = {
        "language_id": language_id, 
        "source_code": req_data.get('source_code'), 
        "stdin": req_data.get('stdin', '')
    }

    try:
        res = requests.post(f"{JUDGE0_API_URL}/submissions?wait=true", json=payload, timeout=20)
        result = res.json()
        return jsonify({
            "stdout": result.get("stdout"),
            "stderr": result.get("stderr"),
            "status": result.get("status", {}).get("description")
        }), 200
    except Exception as e:
        return jsonify({"error": "Code execution failed."}), 500


# --- 3. Submit and Analyze Code ---
@practice_bp.route('/practice/submit', methods=['POST'])
def submit_practice_code():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    req_data = request.get_json()
    language = req_data.get('language')
    source_code = req_data.get('source_code') # This is the user's code
    question = req_data.get('question')
    difficulty = req_data.get('difficulty')
    skill = req_data.get('skill')
    
    try:
        # AI Analysis (Logic remains same, prompt removed for brevity)
        # --- 1. Get AI Analysis (With SQL-aware prompt) ---
        is_sql = "sql" in skill.lower() or "mysql" in skill.lower()

        if is_sql:
            prompt = f"""
            You are an expert SQL judge. Analyze the user's query based on the problem and schema.
            Problem Title: {question.get('title', 'N/A')}
            Problem Description: {question.get('description', 'N/A')}
            Schema Setup Script (to create tables):
            ```sql
            {question.get('setup_script', 'N/A')}
            ```
            Correct Solution Query:
            ```sql
            {question.get('solution_query', 'N/A')}
            ```
            User's SQL Query:
            ```sql
            {source_code}
            ```
            Your Task: Provide analysis and numerical scores.
            Response Format: Your response MUST be a valid JSON object with keys:
            * `overall_status`: (String) e.g., "Correct", "Incorrect", "Partially Correct".
            * `summary_feedback`: (String) 2-3 sentences.
            * `scores`: (Object) with keys: `correctness` (1-10), `efficiency` (1-10), `readability` (1-10), `robustness` (1-10).
            
            Generate the JSON object now. Do NOT include ```json markdown.
            """
        else:
            prompt = f"""
            You are an expert programming judge. Analyze the user's code based on the problem.
            Problem Title: {question.get('title', 'N/A')}
            Problem Difficulty: {difficulty}
            Target Skill: {skill}
            Problem Description: {question.get('description', 'N/A')}
            User's Code ({language}):
            ```
            {source_code}
            ```
            Your Task: Provide analysis and numerical scores.
            Response Format: Your response MUST be a valid JSON object with keys:
            * `overall_status`: (String) e.g., "Likely Correct", "Potential Issues Found".
            * `summary_feedback`: (String) 2-3 sentences.
            * `scores`: (Object) with keys: `correctness`, `efficiency`, `readability`, `robustness` (scores 1-10).
            
            Generate the JSON object now. Do NOT include ```json markdown.
            """
        response = groq_model.generate_content(prompt)
        cleaned_text = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        analysis_data = json.loads(cleaned_text)

        # Save to MongoDB (Native dicts - no json.dumps)
        db.practice_history.insert_one({
            "user_id": user_id,
            "skill": req_data.get('skill'),
            "difficulty": req_data.get('difficulty'),
            "question_data": req_data.get('question'), 
            "user_code": req_data.get('source_code'),
            "ai_analysis": analysis_data,
            "overall_status": analysis_data.get('overall_status'),
            "attempted_at": datetime.now()
        })
        return jsonify(analysis_data), 200
    except Exception as e:
        return jsonify({"error": "Analysis failed"}), 500


# --- 4. Explain Feedback ---
@practice_bp.route('/practice/explain', methods=['POST'])
def explain_practice_feedback():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Unauthorized"}), 401
    
    req_data = request.get_json()
    user_code = req_data.get('user_code')
    summary_feedback = req_data.get('summary_feedback')
    prompt = f"""
        A student is practicing coding and is confused by some feedback.
        Act as a friendly, encouraging tutor.

        Here is the student's code:
        ```
        {user_code}
        ```

        The AI analysis gave this feedback:
        "{summary_feedback}"

        Your Task:
        Explain this feedback in simple, encouraging terms (2-3 sentences).
        Give a small, general hint on how to fix it or what to think about,
        but DO NOT give the full solution or write any code.

        Example (if feedback was "Low robustness"):
        "Great start! 'Low robustness' just means the code might crash if it gets an unexpected input. For example, what would happen if the list was empty? Try thinking about how you can handle that case at the beginning of your function!"
        
        Example (if feedback was "Inefficient algorithm"):
        "Good job getting it to work! 'Inefficient' means there might be a faster way. Your code is using a nested loop, which can be slow on big lists. Think about if you could solve this by looping just once, maybe using a Set or a Dictionary to store values you've already seen."
        
        Now, provide the explanation for the student's feedback:
        """
    
    try:
        response = groq_model.generate_content(prompt)
        return jsonify({"explanation": response.text.strip()}), 200
    except:
        return jsonify({"error": "Explanation failed"}), 500


# --- 5. Weakest Skill (MongoDB Aggregation) ---
@practice_bp.route('/practice/weakest-skill', methods=['GET'])
def get_weakest_skill():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    # MongoDB Pipeline replacing SQL AVG(CASE...)
    pipeline = [
        {"$match": {"user_id": user_id}},
        {"$project": {
            "skill": 1,
            "score": {
                "$switch": {
                    "branches": [
                        {"case": {"$regexMatch": {"input": "$overall_status", "regex": "Correct", "options": "i"}}, "then": 10},
                        {"case": {"$regexMatch": {"input": "$overall_status", "regex": "Partial", "options": "i"}}, "then": 5},
                        {"case": {"$regexMatch": {"input": "$overall_status", "regex": "Issue|Incorrect", "options": "i"}}, "then": 3}
                    ], "default": 0
                }
            }
        }},
        {"$group": {"_id": "$skill", "avg_score": {"$avg": "$score"}}},
        {"$sort": {"avg_score": 1}},
        {"$limit": 1}
    ]
    
    try:
        result = list(db.practice_history.aggregate(pipeline))
        if not result or result[0]['avg_score'] > 8.0:
            return jsonify({"weakest_skill": None}), 200
        return jsonify({"weakest_skill": result[0]['_id']}), 200
    except:
        return jsonify({"error": "Failed to fetch stats"}), 500


# --- 6. Practice History ---
@practice_bp.route('/practice/history', methods=['GET'])
def get_practice_history():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    db = get_db()
    try:
        history = db.practice_history.find({"user_id": user_id}).sort("attempted_at", -1).limit(20)
        output = []
        for item in history:
            item["_id"] = str(item["_id"]) # Convert ObjectId for JSON
            item["attempted_at"] = item["attempted_at"].strftime('%d %b %Y, %I:%M %p')
            output.append(item)
        return jsonify({"history": output}), 200
    except:
        return jsonify({"error": "History retrieval failed"}), 500
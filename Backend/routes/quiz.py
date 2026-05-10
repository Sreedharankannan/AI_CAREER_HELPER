# routes/quiz.py
from flask import Blueprint, request, jsonify
import jwt
import json
import re
import traceback
import hashlib
from datetime import datetime, timedelta
from bson import ObjectId  # Crucial for MongoDB ID lookups
from db_config import get_db  # Updated for MongoDB
from config import SECRET_KEY
from api_config import groq_model

quiz_bp = Blueprint('quiz', __name__)

# --- Configuration ---
QUIZ_RETRY_COOLDOWN = timedelta(hours=0.1) 
PASS_PERCENTAGE = 80 
QUIZ_CACHE_VALIDITY = timedelta(days=2) 

def _is_coding_topic(title):
    coding_keywords = ['python', 'java', 'javascript', 'c++', 'sql', 'html', 'css', 'react', 'flask', 'node.js', 'api']
    return any(keyword in title.lower() for keyword in coding_keywords)

def _normalize_answer(text):
    if not isinstance(text, str): return ""
    return re.sub(r'[^a-z0-9]', '', text.lower())

# --- 1. Generate/Retrieve Quiz (with MongoDB Cache) ---
@quiz_bp.route('/generate-quiz', methods=['POST'])
def generate_quiz():
    token = request.cookies.get("token")
    if not token: return jsonify({"error": "Authentication required."}), 401
    try:
        jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
    except:
        return jsonify({"error": "Invalid or expired session."}), 401

    req_data = request.get_json()
    course_title = req_data.get('course_title')
    course_description = req_data.get('course_description')

    if not course_title or not course_description:
        return jsonify({"error": "Course title and description are required."}), 400

    identifier_string = f"{course_title.strip().lower()}::{course_description.strip().lower()}"
    course_identifier = hashlib.sha256(identifier_string.encode('utf-8')).hexdigest()

    db = get_db()
    try:
        # Check Cache
        now = datetime.now()
        cache_limit = now - QUIZ_CACHE_VALIDITY

        cached = db.generated_quizzes.find_one({
            "course_identifier": course_identifier, 
            "generated_at": {"$gte": cache_limit}
        })

        if cached:
            # Update last used timestamp
            db.generated_quizzes.update_one({"_id": cached["_id"]}, {"$set": {"last_used_at": now}})
            return jsonify({
                "quiz_title": cached.get('quiz_title'),
                "questions": cached.get('questions') # Already a list in MongoDB!
            }), 200

        # Generate New via Groq
        if not groq_model: return jsonify({"error": "AI Model not available."}), 503
        
        coding_instructions = ""
        if _is_coding_topic(course_title):
            coding_instructions = """
            - **Coding Questions:** Since this is a coding topic, include at least 5 `coding` type questions. For these, provide a problem description and a simple example of the expected output. The `correct_answer` should be a functional block of code.
            """
        prompt = f"""
        You are an expert technical instructor. Create a comprehensive quiz with 4 to 7 questions for a learning step titled "{course_title}" with the description "{course_description}".
        RULES:
        1.  **JSON Format:** MUST be a valid JSON object.
        2.  **Question Types:** Mix of `multiple-choice`, `short-answer`, and `coding` (if applicable).
        3.  **Correct Answer:** Provide `correct_answer` for ALL questions. For short-answer, include common abbreviations in parentheses.
        {coding_instructions}
        JSON structure MUST be:
        {{
          "quiz_title": "Quiz for {course_title}",
          "questions": [ {{ "question_text": "...", "type": "...", "options": [...], "correct_answer": "..." }}, ... ]
        }}
        Generate ONLY the JSON object.
        """
        response = groq_model.generate_content(prompt)
        cleaned_json = re.sub(r'^```(json)?\s*|\s*```$', '', response.text, flags=re.MULTILINE | re.DOTALL).strip()
        quiz_data = json.loads(cleaned_json)

        # Store in Cache (Upsert replaces ON DUPLICATE KEY UPDATE)
        db.generated_quizzes.update_one(
            {"course_identifier": course_identifier},
            {"$set": {
                "quiz_title": quiz_data.get('quiz_title'),
                "questions": quiz_data.get('questions'),
                "generated_at": now,
                "last_used_at": now
            }},
            upsert=True
        )

        return jsonify(quiz_data), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Quiz generation failed."}), 500


# --- 2. Check Eligibility (considering Cooldown) ---
@quiz_bp.route('/check-quiz-eligibility', methods=['POST'])
def check_quiz_eligibility():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    req_data = request.get_json()
    roadmap_id = str(req_data.get('roadmap_id'))
    stage_idx = req_data.get('stage_index')
    step_idx = req_data.get('step_index')

    db = get_db()
    try:
        # Check if completed
        progress = db.user_roadmap_progress.find_one({
            "user_id": user_id, "roadmap_id": roadmap_id, 
            "stage_index": stage_idx, "step_index": step_idx
        })

        if progress and progress.get('is_completed'):
            return jsonify({"eligible": False, "reason": "already_completed"}), 200

        if not progress: return jsonify({"eligible": True}), 200

        # Check last attempt for cooldown
        last_attempt = db.quiz_history.find_one(
            {"progress_id": str(progress["_id"])},
            sort=[("attempted_at", -1)]
        )

        if not last_attempt: return jsonify({"eligible": True}), 200
        if last_attempt.get('passed'): return jsonify({"eligible": False, "reason": "already_passed"}), 200

        retry_at = last_attempt['attempted_at'] + QUIZ_RETRY_COOLDOWN
        if datetime.now() >= retry_at:
            return jsonify({"eligible": True}), 200
        
        minutes_left = max(1, round((retry_at - datetime.now()).total_seconds() / 60))
        return jsonify({"eligible": False, "reason": "cooldown_active", "minutes_remaining": minutes_left}), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500


# --- 3. Submit Quiz and Unlock Next Step ---
@quiz_bp.route('/submit-quiz', methods=['POST'])
def submit_quiz():
    token = request.cookies.get("token")
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = data["user_id"]
    except: return jsonify({"error": "Unauthorized"}), 401

    req_data = request.get_json()
    user_answers = req_data.get('user_answers')
    quiz_data = req_data.get('quiz_data')
    roadmap_id = str(req_data.get('roadmap_id'))
    stage_idx = req_data.get('stage_index')
    step_idx = req_data.get('step_index')

    questions = quiz_data.get('questions', [])
    score = 0
    detailed_results = []

    for q in questions:
        q_text = q['question_text']
        correct = q['correct_answer']
        u_ans = next((a.get('answer') for a in user_answers if a.get('question_text') == q_text), None)
        
        is_correct = _normalize_answer(u_ans) in _normalize_answer(correct) or _normalize_answer(correct) in _normalize_answer(u_ans)
        if is_correct: score += 1
        
        detailed_results.append({"question": q_text, "user_answer": u_ans, "correct_answer": correct, "is_correct": is_correct})

    percentage = (score / len(questions)) * 100 if questions else 0
    passed = percentage >= PASS_PERCENTAGE
    is_roadmap_complete = False

    db = get_db()
    try:
        # 1. Update/Create Progress
        progress = db.user_roadmap_progress.find_one_and_update(
            {"user_id": user_id, "roadmap_id": roadmap_id, "stage_index": stage_idx, "step_index": step_idx},
            {"$set": {"is_completed": passed, "test_score": percentage, "completed_at": datetime.now() if passed else None}},
            upsert=True, return_document=True
        )

        # 2. Save History
        db.quiz_history.insert_one({
            "user_id": user_id, "progress_id": str(progress["_id"]),
            "quiz_title": quiz_data.get('quiz_title'), "score": percentage,
            "passed": passed, "quiz_data": detailed_results, "attempted_at": datetime.now()
        })

        # 3. Logic to Unlock Next Step
        if passed:
            roadmap_doc = db.roadmaps.find_one({"_id": ObjectId(roadmap_id)})
            if roadmap_doc:
                full_roadmap = roadmap_doc['roadmap'] # Native list
                
                next_stage, next_step = stage_idx, step_idx + 1
                if next_step >= len(full_roadmap[stage_idx].get('steps', [])):
                    next_stage, next_step = stage_idx + 1, 0
                
                if next_stage < len(full_roadmap):
                    db.user_roadmap_progress.update_one(
                        {"user_id": user_id, "roadmap_id": roadmap_id, "stage_index": next_stage, "step_index": next_step},
                        {"$set": {"is_unlocked": True}}, upsert=True
                    )
                else:
                    is_roadmap_complete = True

        return jsonify({"success": True, "score": percentage, "passed": passed, "detailed_results": detailed_results, "is_roadmap_complete": is_roadmap_complete}), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Submission failed."}), 500
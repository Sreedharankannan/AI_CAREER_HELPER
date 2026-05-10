# routes/feedback.py
from flask import Blueprint, request, jsonify
import jwt
import traceback
from datetime import datetime
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY

feedback_bp = Blueprint('feedback', __name__)

@feedback_bp.route('/submit', methods=['POST'])
def submit_feedback():
    """Receives and stores user feedback on AI-generated content in MongoDB."""
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Authentication required."}), 401

    try:
        user_data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = user_data["user_id"] # This is the string ID from MongoDB
    except (jwt.ExpiredSignatureError, jwt.InvalidTokenError):
        return jsonify({"error": "Invalid or expired session."}), 401

    req_data = request.get_json()
    feedback_type = req_data.get('type') # e.g., 'roadmap', 'recommendation'
    item_id = req_data.get('itemId')     # The _id of the item as a string
    rating = req_data.get('rating')      # Integer 1-5
    comment = req_data.get('comment', None)

    # --- Basic Validation ---
    if not feedback_type or not item_id or rating is None:
        return jsonify({"error": "Missing required data (type, itemId, rating)."}), 400

    if not isinstance(rating, int) or not (1 <= rating <= 5):
        return jsonify({"error": "Rating must be an integer between 1 and 5."}), 400

    allowed_types = ['roadmap', 'recommendation', 'quiz', 'skill_analysis', 'practice_question', 'job_query']
    if feedback_type not in allowed_types:
        return jsonify({"error": f"Invalid feedback type."}), 400

    # --- Store in MongoDB ---
    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500

    try:
        # Construct the feedback document
        feedback_doc = {
            "user_id": user_id,
            "feedback_type": feedback_type,
            "item_id": str(item_id), # Ensure it's stored as a string
            "rating": rating,
            "comment": comment,
            "created_at": datetime.now() # MongoDB stores this natively as a Date object
        }

        # Insert into the 'ai_feedback' collection
        db.ai_feedback.insert_one(feedback_doc)

        print(f"✅ Feedback stored: User {user_id}, Type: {feedback_type}")
        return jsonify({"success": True, "message": "Feedback submitted successfully!"}), 201

    except Exception as e:
        print(f"❌ Error storing feedback: {e}")
        traceback.print_exc()
        return jsonify({"error": "An internal server error occurred while saving feedback."}), 500
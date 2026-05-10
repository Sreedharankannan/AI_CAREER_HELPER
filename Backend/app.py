from flask import Flask, send_from_directory
from flask_cors import CORS
import os

# --- Import Blueprints ---
from routes.signup import signup_bp
from routes.login import login_bp
from routes.user_profile import user_profile_bp
from routes.user_details import user_details_bp
from routes.skill_gap import skill_gap_bp
from routes.extract import extract_bp
from routes.dashboard_previews import dashboard_previews_bp
from routes.roadmap import roadmap_bp
from routes.quiz import quiz_bp
from routes.learning_recs import learning_recs_bp
from routes.achievements import achievements_bp
from routes.job_recs import job_recs_bp
from routes.practice import practice_bp
from routes.feedback import feedback_bp
from routes.news_feed import news_feed_bp
from routes.whats_next import whats_next_bp
from routes.saved_jobs import saved_jobs_bp
from routes.ai_helpers import ai_helpers_bp
from routes.projects import projects_bp
from routes.chatbot import chatbot_bp
from routes.stats import stats_bp
from routes.certificates import certificates_bp

app = Flask(__name__)

# --- CORS Configuration ---
CORS(app, 
     supports_credentials=True, 
     origins=["http://localhost:5173"]) 

# --- Resume/File Serving Logic ---
# This ensures Flask can serve the 'uploads' folder to your React frontend
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')

@app.route('/uploads/<path:filename>')
def serve_uploads(filename):
    """Allows the browser to open PDF resumes stored in the uploads folder."""
    return send_from_directory(UPLOAD_FOLDER, filename)

# --- Register Blueprints ---
app.register_blueprint(signup_bp, url_prefix="/api/auth")
app.register_blueprint(login_bp, url_prefix="/api/auth")
app.register_blueprint(user_profile_bp, url_prefix="/api/user")
app.register_blueprint(user_details_bp, url_prefix="/api/user")
app.register_blueprint(skill_gap_bp, url_prefix="/api/user")
app.register_blueprint(extract_bp, url_prefix="/api/user/extract-skills")
app.register_blueprint(dashboard_previews_bp, url_prefix='/api/user')
app.register_blueprint(roadmap_bp, url_prefix="/api/user")
app.register_blueprint(quiz_bp, url_prefix="/api/user")
app.register_blueprint(learning_recs_bp, url_prefix='/api/user')
app.register_blueprint(achievements_bp, url_prefix="/api/user")
app.register_blueprint(job_recs_bp, url_prefix="/api/user")
app.register_blueprint(practice_bp, url_prefix="/api/user")
app.register_blueprint(feedback_bp, url_prefix="/api/feedback")
app.register_blueprint(news_feed_bp, url_prefix="/api/user")
app.register_blueprint(whats_next_bp, url_prefix="/api/user")
app.register_blueprint(saved_jobs_bp, url_prefix="/api/user")
app.register_blueprint(ai_helpers_bp, url_prefix="/api/user")
app.register_blueprint(projects_bp, url_prefix="/api/user")
app.register_blueprint(chatbot_bp, url_prefix="/api/user")
app.register_blueprint(stats_bp, url_prefix='/api/user')
app.register_blueprint(certificates_bp, url_prefix='/api/user')

# --- Health Check Route ---
@app.route('/health')
def health_check():
    return {"status": "healthy", "database": "mongodb_atlas"}, 200

if __name__ == "__main__":
    app.run(debug=True, use_reloader=False, port=5000, host="0.0.0.0")
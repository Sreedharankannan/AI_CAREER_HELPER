# routes/news_feed.py
from flask import Blueprint, request, jsonify
import jwt
import requests
import traceback
from datetime import datetime, timedelta
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY, NEWS_API_KEY

news_feed_bp = Blueprint('news_feed', __name__)

# --- NewsAPI Configuration ---
NEWS_API_ENDPOINT = "https://newsapi.org/v2/everything"
MAX_ARTICLES = 4
news_feed_cache = {} 
CACHE_DURATION = timedelta(hours=1) 

@news_feed_bp.route('/news-feed', methods=['GET'])
def get_news_feed_via_api():
    """Fetches user's news feed using MongoDB data and an in-memory cache."""
    token = request.cookies.get("token")
    if not token:
        return jsonify({"error": "Authentication required."}), 401

    try:
        user_data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        user_id = user_data["user_id"]
    except:
        return jsonify({"error": "Invalid or expired session."}), 401

    # --- Check Cache ---
    now = datetime.now()
    if user_id in news_feed_cache:
        cached_entry = news_feed_cache[user_id]
        if now - cached_entry['timestamp'] < CACHE_DURATION:
            return jsonify({"news_feed": cached_entry['data']}), 200

    if not NEWS_API_KEY:
        return jsonify({"news_feed": [], "message": "News service not configured."}), 200

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed."}), 500

    try:
        topics = set()

        # 1. Fetch Roadmap Domains (SQL SELECT replacement)
        roadmaps = db.roadmaps.find({"user_id": user_id}, {"domain": 1})
        for r in roadmaps:
            if r.get('domain'): topics.add(r['domain'].strip())

        # 2. Fetch User Profile Details (Skills & Domain)
        details = db.user_details.find_one({"user_id": user_id})
        if details:
            # MongoDB stores lists natively - no json.loads() needed!
            domain_list = details.get('domain', [])
            if isinstance(domain_list, list):
                for d in domain_list: topics.add(d.strip())
            
            manual_skills = details.get('skills', [])
            if isinstance(manual_skills, list):
                for s in manual_skills[:5]: topics.add(s.strip())

        # 3. Fetch Extracted Skills
        extracted = db.extract_skills.find_one({"user_id": user_id})
        if extracted:
            extracted_skills = extracted.get('skills', [])
            if isinstance(extracted_skills, list):
                for s in extracted_skills[:5]: topics.add(s.strip())

        if not topics:
            news_feed_cache[user_id] = {'data': [], 'timestamp': now}
            return jsonify({"news_feed": [], "message": "Update your profile to see news."}), 200

        # --- Construct News API Query ---
        query_terms = sorted(list(topics), key=len, reverse=True)
        search_query = " OR ".join([f'"{term}"' if ' ' in term else term for term in query_terms])

        # --- Call News API ---
        headers = {'X-Api-Key': NEWS_API_KEY}
        params = { 'q': search_query, 'language': 'en', 'sortBy': 'relevancy', 'pageSize': 10 }
        
        response = requests.get(NEWS_API_ENDPOINT, headers=headers, params=params, timeout=12)
        response.raise_for_status()
        news_api_data = response.json()

        # --- Format Results ---
        if not news_api_data.get('articles'):
            news_feed_cache[user_id] = {'data': [], 'timestamp': now}
            return jsonify({"news_feed": [], "message": "No news found."}), 200

        formatted_feed = []
        for article in news_api_data['articles']:
            if not article.get('description') or article.get('title') == '[Removed]': 
                continue
            formatted_feed.append({
                "title": article.get('title'),
                "link": article.get('url'),
                "summary": article['description'][:150] + '...'
            })
            if len(formatted_feed) >= MAX_ARTICLES: break

        # Update Cache
        news_feed_cache[user_id] = {'data': formatted_feed, 'timestamp': now}
        return jsonify({"news_feed": formatted_feed}), 200

    except Exception as e:
        print(f"❌ News Feed Error: {e}")
        return jsonify({"error": "Internal server error fetching news."}), 500

def clear_news_cache(user_id):
    """Removes a user's news feed from the in-memory cache."""
    news_feed_cache.pop(user_id, None)
import os
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv()

def get_db():
    try:
        # The string you copied from Atlas (stored in .env)
        client = MongoClient(os.getenv("MONGO_URI"))
        
        # This will point to a database named 'SkillFlowAI'
        db = client[os.getenv("DB_NAME", "SkillFlowAI")]
        return db
    except Exception as e:
        print(f"❌ MongoDB Connection Error: {e}")
        return None
import string
import random
import jwt
import datetime
from flask import Blueprint, request, jsonify
from db_config import get_db  # Updated to MongoDB get_db
from config import SECRET_KEY
from bson import ObjectId  # Crucial for MongoDB ID lookups

certificates_bp = Blueprint('certificates', __name__)

def get_user_id(token):
    """Helper to decode JWT and return user_id string."""
    try:
        data = jwt.decode(token, SECRET_KEY, algorithms=["HS256"])
        return data["user_id"]
    except Exception as e:
        print(f"JWT Decode Error: {e}")
        return None

def generate_random_id(length=8):
    """Generates a random 8-character string of uppercase letters and numbers."""
    chars = string.ascii_uppercase + string.digits
    return ''.join(random.choice(chars) for _ in range(length))

@certificates_bp.route('/certificates/claim/<string:roadmap_id>', methods=['POST'])
def claim_certificate(roadmap_id):
    """
    Verifies completion using the Absolute Check method in MongoDB 
    and issues a unique 8-character certificate ID.
    """
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    
    if not user_id:
        return jsonify({"error": "Unauthorized access"}), 401

    db = get_db()
    if not db:
        return jsonify({"error": "Database connection failed"}), 500

    try:
        # --- STEP 1: Absolute Completion Check ---
        # 1.1 Fetch the roadmap definition
        roadmap_record = db.roadmaps.find_one({"_id": ObjectId(roadmap_id)})

        if not roadmap_record or 'roadmap' not in roadmap_record:
            return jsonify({"error": "Roadmap definition not found"}), 404

        domain_name = roadmap_record.get('domain')
        # In MongoDB, roadmap is already a Python dictionary! No json.loads needed.
        roadmap_data = roadmap_record['roadmap']
        
        # 1.2 Calculate absolute total steps
        absolute_total_steps = 0
        for stage in roadmap_data:
            absolute_total_steps += len(stage.get('steps', []))

        if absolute_total_steps == 0:
            return jsonify({"error": "Roadmap contains no steps"}), 400

        # 1.3 Count user's completed steps in this roadmap
        completed_count = db.user_roadmap_progress.count_documents({
            "user_id": user_id, 
            "roadmap_id": roadmap_id, 
            "is_completed": True
        })

        # Logic Gate: Check if user is actually finished
        if completed_count < absolute_total_steps:
            return jsonify({
                "error": "Roadmap is not fully completed",
                "progress_details": {
                    "completed": completed_count,
                    "required": absolute_total_steps,
                    "percentage": round((completed_count / absolute_total_steps) * 100, 2)
                }
            }), 400

        # --- STEP 2: Duplicate Prevention ---
        existing = db.certificates.find_one({
            "user_id": user_id, 
            "roadmap_id": roadmap_id
        })
        if existing:
            return jsonify({
                "message": "Certificate already exists", 
                "hash": existing['certificate_hash']
            }), 200

        # --- STEP 3: Generate Unique ID ---
        unique_hash = ""
        while True:
            unique_hash = generate_random_id(8)
            if not db.certificates.find_one({"certificate_hash": unique_hash}):
                break

        # --- STEP 4: Issue Certificate ---
        new_cert = {
            "user_id": user_id,
            "roadmap_id": roadmap_id,
            "domain_name": domain_name,
            "certificate_hash": unique_hash,
            "issued_at": datetime.datetime.now()
        }
        
        db.certificates.insert_one(new_cert)

        return jsonify({
            "message": "Success! Certificate generated.", 
            "hash": unique_hash,
            "domain": domain_name
        }), 201

    except Exception as e:
        print(f"Error in claim_certificate: {e}")
        return jsonify({"error": "Internal server error"}), 500

@certificates_bp.route('/certificates/my', methods=['GET'])
def get_user_certificates():
    """Retrieves all certificates earned by the logged-in user from MongoDB."""
    token = request.cookies.get("token")
    user_id = get_user_id(token)
    
    if not user_id:
        return jsonify({"error": "Unauthorized access"}), 401

    db = get_db()
    try:
        # Fetch certificates sorted by newest first
        certs_cursor = db.certificates.find({"user_id": user_id}).sort("issued_at", -1)
        
        certs_list = []
        for cert in certs_cursor:
            certs_list.append({
                "id": str(cert["_id"]),
                "domain_name": cert.get("domain_name"),
                "certificate_hash": cert.get("certificate_hash"),
                "issued_at": cert["issued_at"].strftime('%Y-%m-%d %H:%M:%S') if cert.get("issued_at") else "N/A"
            })
                
        return jsonify(certs_list), 200
    except Exception as e:
        print(f"Error in get_user_certificates: {e}")
        return jsonify({"error": "Could not fetch certificates"}), 500
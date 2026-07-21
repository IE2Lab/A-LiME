from flask import Flask, jsonify, request

app = Flask(__name__)

users = {}

@app.route('/users/<int:user_id>', methods=['GET'])

def get_user(user_id):
    """ Returns user info by ID"""

    user = users.get(user_id)
    if user:
        return jsonify({"id": user_id, "name": user}), 200
    return jsonify({"error": "user not found"}), 404

@app.route('/users', methods=['POST'])

def add_user():
    """ Adds a new user"""
    data = request.json
    user_id = data.get("id")
    name = data.get("name")

    if not user_id or not name:
        return jsonify({"error": "Invalid data"}), 400
    
    if user_id in users:
        return jsonify({"error": "user already exisits"}), 400
    
    users[user_id]  = name
    return jsonify({"id": user_id, "name": name}), 201





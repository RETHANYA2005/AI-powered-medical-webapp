import requests

# Test registration
register_url = "http://127.0.0.1:5000/register"
register_data = {"username": "testuser", "password": "testpass"}
response = requests.post(register_url, json=register_data)
print("Register response:", response.json())

# Test login
login_url = "http://127.0.0.1:5000/login"
login_data = {"username": "testuser", "password": "testpass"}
response = requests.post(login_url, json=login_data)
print("Login response:", response.json())

# Extract session cookie
session_cookie = response.cookies.get('session')

# Test analyze endpoint
analyze_url = "http://127.0.0.1:5000/analyze"
analyze_data = {"text": "I have a headache. What should I do?", "lang": "en"}
headers = {"Cookie": f"session={session_cookie}"}
response = requests.post(analyze_url, data=analyze_data, headers=headers)
print("Analyze response:", response.json())

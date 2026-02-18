import requests
import os

# Test OCR functionality
url = 'http://127.0.0.1:5000/analyze'

# Create a session to maintain cookies
session = requests.Session()

# First, login (assuming default credentials or create a user)
login_data = {
    'username': 'testuser',
    'password': 'testpass'
}

# Register first if needed
register_response = session.post('http://127.0.0.1:5000/register', json=login_data)
print('Register response:', register_response.json())

# Then login
login_response = session.post('http://127.0.0.1:5000/login', json=login_data)
print('Login response:', login_response.json())

# Now test image upload
if os.path.exists('test_image.png'):
    with open('test_image.png', 'rb') as f:
        files = {'file': ('test_image.png', f, 'image/png')}
        data = {'text': 'Test message', 'lang': 'ta'}
        response = session.post(url, files=files, data=data)
        print('OCR Test response:', response.json())
else:
    print('Test image not found')

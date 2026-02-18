from flask import Flask, request, jsonify, session, render_template, redirect, send_file
from flask_cors import CORS
import sqlite3
import time
import os
from werkzeug.security import generate_password_hash, check_password_hash
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# Register font for Tamil support in PDF
try:
    pdfmetrics.registerFont(TTFont('ArialUnicodeMS', 'C:\\Windows\\Fonts\\ARIALUNI.TTF'))
    pdf_font = 'ArialUnicodeMS'
    pdf_font_bold = 'ArialUnicodeMS'
except:
    pdf_font = 'Helvetica'
    pdf_font_bold = 'Helvetica-Bold'
import PyPDF2
from PIL import Image

import pytesseract
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


# ===== GROQ =====
from groq import Groq

# ===== RAG =====
from sentence_transformers import SentenceTransformer
import faiss
import numpy as np

app = Flask(__name__)
app.secret_key = "secret123"
CORS(app, supports_credentials=True)

# ===== SECURE API KEY =====
import os
groq_api_key = os.getenv("GROQ_API_KEY")

MODEL_NAME = "openai/gpt-oss-20b"

# ===== RAG SETUP =====
embed_model = SentenceTransformer("all-MiniLM-L6-v2")

documents = [
    "Fever is commonly caused by viral infections.",
    "Drink 2–3 liters of water daily.",
    "Exercise improves immunity.",
    "Sleep 7–8 hours daily.",
    "Headache may be due to dehydration.",
    "Mental stress affects health.",
    "Women should monitor iron levels.",
    "Diabetes requires diet control.",
    "Avoid junk food frequently.",
    "Consult doctor if symptoms last 3 days."
]

doc_vectors = embed_model.encode(documents)
dimension = doc_vectors.shape[1]
index = faiss.IndexFlatL2(dimension)
index.add(np.array(doc_vectors))

def retrieve_context(query):
    q_vector = embed_model.encode([query])
    _, I = index.search(np.array(q_vector), k=2)
    return " ".join([documents[i] for i in I[0]])

# ===== DATABASE =====
def get_db():
    db_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "database.db")
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    return con

def init_db():
    con = get_db()
    cur = con.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE,
        password TEXT,
        full_name TEXT
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS chat_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        message TEXT,
        reply TEXT,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS crm(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        age TEXT,
        gender TEXT,
        height TEXT,
        weight TEXT,
        allergy TEXT,
        blood_group TEXT,
        notes TEXT,
        name TEXT,
        health_goals TEXT
    )
    """)

    # Add missing columns if they don't exist (for database migration)
    try:
        cur.execute("ALTER TABLE crm ADD COLUMN name TEXT")
    except sqlite3.OperationalError:
        pass  # column already exists

    try:
        cur.execute("ALTER TABLE crm ADD COLUMN health_goals TEXT")
    except sqlite3.OperationalError:
        pass  # column already exists

    con.commit()
    con.close()

init_db()

# ===== RATE LIMIT =====
TEXT_LIMIT = 10
RATE_WINDOW = 60
rate_store = {}

def check_rate_limit(key, limit):
    now = time.time()
    if key not in rate_store:
        rate_store[key] = []
    rate_store[key] = [t for t in rate_store[key] if now - t < RATE_WINDOW]
    if len(rate_store[key]) >= limit:
        return False
    rate_store[key].append(now)
    return True

# ===== HISTORY =====
def get_recent_history(user_id, limit=5):
    con = get_db()
    cur = con.cursor()
    cur.execute("""
        SELECT message, reply FROM chat_history
        WHERE user_id=?
        ORDER BY timestamp DESC LIMIT ?
    """, (user_id, limit))
    rows = cur.fetchall()
    con.close()
    return rows[::-1]

# ===== CRM =====
def get_crm(user_id):
    con = get_db()
    cur = con.cursor()
    cur.execute("SELECT * FROM crm WHERE user_id=?", (user_id,))
    data = cur.fetchone()
    con.close()
    return data

# ===== SAVE PROFILE =====
@app.route("/save-profile", methods=["POST"])
def save_profile():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401

    try:
        d = request.json
        con = get_db()
        cur = con.cursor()

        # Check if profile exists
        cur.execute("SELECT id FROM crm WHERE user_id=?", (session["user_id"],))
        row = cur.fetchone()

        if row:
            # Update existing
            cur.execute("""
            UPDATE crm SET age=?, gender=?, height=?, weight=?, allergy=?, blood_group=?, notes=?, name=?, health_goals=?
            WHERE user_id=?
            """, (
                d.get("age"),
                d.get("gender"),
                d.get("height"),
                d.get("weight"),
                d.get("allergy"),
                d.get("blood_group"),
                d.get("notes"),
                d.get("name"),
                d.get("health_goals"),
                session["user_id"]
            ))
        else:
            # Insert new
            cur.execute("""
            INSERT INTO crm (user_id, age, gender, height, weight, allergy, blood_group, notes, name, health_goals)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """, (
                session["user_id"],
                d.get("age"),
                d.get("gender"),
                d.get("height"),
                d.get("weight"),
                d.get("allergy"),
                d.get("blood_group"),
                d.get("notes"),
                d.get("name"),
                d.get("health_goals")
            ))

        con.commit()
        con.close()
        print(f"Profile saved successfully for user_id: {session['user_id']}")
        return jsonify({"status": "saved"})
    except Exception as e:
        print(f"Error saving profile for user_id {session.get('user_id', 'unknown')}: {e}")
        if 'con' in locals():
            con.rollback()
        return jsonify({"error": str(e)}), 500

# ===== GET PROFILE API =====
@app.route("/api/profile")
def get_profile_api():
    if "user_id" not in session:
        return jsonify({"error": "unauthorized"}), 401

    crm_data = get_crm(session["user_id"])
    profile_data = dict(crm_data) if crm_data else {}
    return jsonify(profile_data)

# ===== PROMPT =====
def health_prompt(text):
    return f"""
You are a health assistant.
No medicine prescription.
Simple lifestyle advice only.
Respond in a professional, neat, and segmented manner. Always use bullet points for lists of advice or steps. Use short paragraphs (1-2 sentences each). Use headings like "Possible Causes:" or "Recommendations:" to organize the response. Avoid long, messy blocks of text. Make it easy to read and understand.

Response Format Order (MANDATORY):
1. Main Heading (Topic Title)
2. Understanding the Issue – 2 to 3 lines paragraph
3. Why It Happens / Causes – 5 lines paragraph
4. Care & Comfort Guidance – 5-10 lines paragraphs with small sub-headings 
5. Food & Lifestyle Advice – paragraph
6. End with a section titled "Recommendations"

Tone Rules:
- Simple English
- Supportive and calm
- add emojis
- No messy symbols
- long bullet lists
- Use spacing between sections


Example format:
Possible Causes:
- Dehydration
- Stress

Recommendations:
- Drink more water
- Rest well

{text}
"""

# ===== AUTH =====
@app.route("/")
def root():
    return redirect("/login")

@app.route("/login")
def login_page():
    return render_template("login.html")

@app.route("/register")
def register_page():
    return render_template("register.html")

@app.route("/register", methods=["POST"])
def register():
    d = request.json
    hashed = generate_password_hash(d["password"])
    try:
        con = get_db()
        cur = con.cursor()
        cur.execute("INSERT INTO users(username,password) VALUES (?,?)",
                    (d["username"], hashed))
        con.commit()
        con.close()
        return jsonify({"status":"success"})
    except:
        return jsonify({"status":"exists"})

@app.route("/login", methods=["POST"])
def login():
    d = request.json
    con = get_db()
    cur = con.cursor()
    cur.execute("SELECT * FROM users WHERE username=?", (d["username"],))
    user = cur.fetchone()
    con.close()

    if user and check_password_hash(user["password"], d["password"]):
        session["user_id"] = user["id"]
        session["username"] = user["username"]
        return jsonify({"status":"success","redirect":"/dashboard"})

    return jsonify({"status":"invalid"})

@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

# ===== DASHBOARD =====
@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect("/login")

    crm_data = get_crm(session["user_id"])
    show_profile = False if crm_data else True

    return render_template(
        "dashboard.html",
        show_profile=show_profile,
        username=session.get("username","User")
    )

# ===== PROFILE PAGE =====
@app.route("/profile")
def profile():
    if "user_id" not in session:
        return redirect("/login")

    crm_data = get_crm(session["user_id"])
    profile_data = dict(crm_data) if crm_data else {}

    return render_template("profile.html", profile=profile_data)

# ===== HEALTH TIPS PAGE =====
@app.route("/health-tips")
def health_tips():
    if "user_id" not in session:
        return redirect("/login")

    tips = [
        "Drink at least 8 glasses of water daily.",
        "Aim for 7-8 hours of sleep each night.",
        "Include fruits and vegetables in every meal.",
        "Exercise for at least 30 minutes a day.",
        "Practice stress-reducing activities like meditation.",
        "Get regular health check-ups.",
        "Maintain a healthy weight.",
        "Avoid smoking and limit alcohol intake.",
        "Wash hands frequently to prevent infections.",
        "Stay socially connected with friends and family."
    ]

    return render_template("health_tips.html", tips=tips)

# ===== SETTINGS PAGE =====
@app.route("/settings")
def settings():
    if "user_id" not in session:
        return redirect("/login")

    return render_template("settings.html")

# ===== DAILY HEALTH TRACKER =====
@app.route("/daily-tracker")
def daily_tracker():
    if "user_id" not in session:
        return redirect("/login")

    return render_template("daily_tracker.html")

# ===== MEAL PLANNER =====
@app.route("/meal-planner")
def meal_planner():
    if "user_id" not in session:
        return redirect("/login")

    return render_template("meal_planner.html")

# ===== WORKOUT PLANNER =====
@app.route("/workout-planner")
def workout_planner():
    if "user_id" not in session:
        return redirect("/login")

    return render_template("workout_planner.html")


# ===== MEDICATION REMINDER =====
@app.route("/medication-reminder")
def medication_reminder():
    if "user_id" not in session:
        return redirect("/login")

    return render_template("medication_reminder.html")


# ===== CHAT HISTORY API =====
@app.route("/history")
def history():
    if "user_id" not in session:
        return jsonify([])
    rows = get_recent_history(session["user_id"], 20)
    return jsonify([dict(r) for r in rows])


# ===== PDF ANALYZER =====
@app.route("/analyze-pdf", methods=["POST"])
def analyze_pdf():
    file = request.files["file"]
    reader = PyPDF2.PdfReader(file)
    text = ""
    for page in reader.pages:
        text += page.extract_text()
    return jsonify({"text": text[:500]})

# ===== ANALYZE TEXT =====
@app.route("/analyze", methods=["POST"])
def analyze():
    if "user_id" not in session:
        return jsonify({"error":"unauthorized"}), 401

    if not check_rate_limit(str(session["user_id"]), TEXT_LIMIT):
        return jsonify({"reply":"Too many requests. Wait 1 minute."})

    text = request.form.get("text","")
    lang = request.form.get("lang","en")
    file = request.files.get("file")

    if file:
        if file.filename.lower().endswith('.pdf'):
            reader = PyPDF2.PdfReader(file)
            extracted_text = ""
            for page in reader.pages:
                extracted_text += page.extract_text()
            text += f"\n\nExtracted from PDF: {extracted_text[:1000]}"
        elif file.filename.lower().endswith(('.png', '.jpg', '.jpeg')):
            try:
                img = Image.open(file)
                extracted_text = pytesseract.image_to_string(img)
                text += f"\n\nExtracted from image: {extracted_text[:1000]}"
            except Exception as e:
                text += f"\n\nImage uploaded but OCR failed: {str(e)}"
                # Try to analyze image content without OCR
                text += f"\n\nPlease describe what you see in the image or provide more context about the image content."

    history = get_recent_history(session["user_id"])
    convo = ""

    for h in history:
        convo += f"User:{h['message']} Assistant:{h['reply']}\n"

    # PROFILE PERSONALIZATION
    crm_data = get_crm(session["user_id"])
    if crm_data:
        convo += f"""
User Profile:
Name: {crm_data['name']}
Age: {crm_data['age']}
Gender: {crm_data['gender']}
Height: {crm_data['height']}
Weight: {crm_data['weight']}
Allergy: {crm_data['allergy']}
Blood Group: {crm_data['blood_group']}
Notes: {crm_data['notes']}
Health Goals: {crm_data['health_goals']}
"""

    context = retrieve_context(text)
    convo += f"Knowledge:{context}\nUser:{text}"

    if lang == 'ta':
        prompt = "நீங்கள் ஒரு ஆரோக்கிய உதவியாளர். எந்த மருந்தும் பரிந்துரை செய்ய வேண்டாம். எளிய வாழ்க்கை முறை ஆலோசனை மட்டுமே. பதிலை தமிழ் மொழியில் மட்டுமே கொடு.\n\n" + convo + "\n\nபதில்:"
    else:
        prompt = health_prompt(convo + "\nRespond in English")

    completion = groq_client.chat.completions.create(
        model=MODEL_NAME,
        messages=[{"role":"user","content":prompt}]
    )

    reply = completion.choices[0].message.content

    # Clean special notations
    import re
    if any(ord(char) > 0x0B80 and ord(char) < 0x0BFF for char in reply):
        # For Tamil text, only remove dashes and markdown
        reply = re.sub(r'--+', '', reply)  # Remove dashes
        reply = re.sub(r'\*\*', '', reply)  # Remove bold markdown
        reply = re.sub(r'\*', '', reply)    # Remove italic markdown
        reply = reply.strip()
    else:
         # Keep letters, spaces, and essential punctuation
        reply = reply.strip()

    # EMERGENCY SUGGESTION
    emergency_words = ["chest pain","accident","breathing","unconscious","severe"]
    if any(w in text.lower() for w in emergency_words):
        city = crm_data["notes"] if crm_data else "your city"
        reply += f"\n\n⚠️ This seems serious. Suggested hospitals in {city}:\n1. Apollo\n2. Global\n3. Government Medical\n4. Fortis\n5. SRM\n6. Kauvery\n7. MIOT\n8. SIMS\n9. Vijaya\n10. MGM"

    con = get_db()
    cur = con.cursor()
    cur.execute("INSERT INTO chat_history(user_id,message,reply) VALUES (?,?,?)",
                (session["user_id"], text, reply))
    con.commit()
    con.close()

    extracted_text = ""
    if file:
        if file.filename.lower().endswith('.pdf'):
            reader = PyPDF2.PdfReader(file)
            for page in reader.pages:
                extracted_text += page.extract_text()
        elif file.filename.lower().endswith(('.png', '.jpg', '.jpeg')):
            try:
                img = Image.open(file)
                extracted_text = pytesseract.image_to_string(img)
            except Exception as e:
                extracted_text = f"OCR failed: {str(e)}"

    return jsonify({"reply": reply.replace("\n", "<br>"), "extracted_text": extracted_text[:500]})


# ===== RUN =====
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)
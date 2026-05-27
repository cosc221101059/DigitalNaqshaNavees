# Digital Naqsha Navees 🏗️

Welcome to **Digital Naqsha Navees**, an intelligent architectural floor plan generation and management system. This platform is designed to streamline the creation of professional-grade floor plans using cutting-edge AI (Google Gemini and FLUX), complete with a robust backend for user, admin, and project management.

---

## 🚀 Features

### **AI-Powered Floor Plan Engine**
- **Intelligent Zoning:** Uses Gemini models to enforce architectural rules (e.g., isolating master ensuites, proper entry flows, public vs. private zoning).
- **Dynamic Grid Planning:** Converts natural language requirements (plot size, room counts, open concept, etc.) into structured JSON layouts.
- **Automated Blueprint Rendering:** Connects with image generation pipelines (e.g., FLUX or Gemini image previews) to render accurate visual blueprints based on generated constraints.

### **User Portal**
- **Studio Dashboard:** Users can input their plot dimensions and structural requirements to instantly generate AI floor plans.
- **Project Management:** Users can save, view, and manage their generated layouts.
- **Authentication:** Secure login and registration flows for all users.

### **Admin Dashboard**
- **User Management:** Super-admins and admins can manage platform users and roles.
- **Queries & Support:** Admins can view and respond to customer queries submitted via the contact page.
- **Analytics Overview:** High-level overview of generated plans and system usage.

---

## 🛠️ Tech Stack

### **Backend**
- **Framework:** FastAPI (Python)
- **Database:** PostgreSQL (via psycopg2) / SQLAlchemy ORM
- **Authentication:** JWT (JSON Web Tokens), Passlib for password hashing
- **AI Integrations:** `google-genai` (Google Gemini Pro), `gradio-client` for AI rendering

### **Frontend**
- **Languages:** HTML5, CSS3, Vanilla JavaScript (and some minimal React/JSX traces)
- **Architecture:** Component-based static files served dynamically via FastAPI's StaticFiles.
- **Styling:** Custom CSS and responsive design patterns.

---

## ⚙️ Prerequisites

Before you begin, ensure you have met the following requirements:
* **Python 3.9+** installed.
* **PostgreSQL** database setup and running locally or in the cloud.
* **Git** for version control.

---

## 💻 Installation & Setup

### 1. Clone the repository
```bash
git clone https://github.com/YOUR-USERNAME/YOUR-REPO-NAME.git
cd "Digital Naqsha Navees"
```

### 2. Set up the Backend
Navigate to the `Backend` directory and set up a virtual environment:
```bash
cd Backend
python -m venv venv

# Activate the virtual environment:
# On Windows:
.\venv\Scripts\activate
# On macOS/Linux:
source venv/bin/activate

# Install dependencies:
pip install -r requirements.txt
```

### 3. Environment Variables
Create a `.env` file inside the `Backend/` folder. Use the `.env.example` as a reference. At a minimum, provide the following details:

```env
# Backend/.env

# Database Configuration
DATABASE_URL=postgresql://user:password@localhost:5432/digital_naqsha_db

# Security & Authentication
SECRET_KEY=your_super_secret_key
ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=1440

# AI Configuration (Gemini)
GEMINI_API_KEY=your_gemini_api_key_here
```

### 4. Initialize Database
Ensure your PostgreSQL server is running. The FastAPI application will automatically create the required database tables via SQLAlchemy metadata on startup.

---

## 🚀 Running the Application

Because the Frontend is statically served by the Backend, you only need to run the FastAPI development server.

```bash
# Ensure you are in the Backend folder with your venv activated
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

The application will be accessible at:
- **Main App (Frontend):** [http://localhost:8000/](http://localhost:8000/)
- **API Documentation (Swagger UI):** [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc API Documentation:** [http://localhost:8000/redoc](http://localhost:8000/redoc)

---

## 📁 Folder Structure

```text
Digital Naqsha Navees/
├── Backend/
│   ├── app/
│   │   ├── controllers/      # API Route Handlers (Auth, Engine, Users, Admin)
│   │   ├── core/             # Security and Configuration (JWT, Settings)
│   │   ├── models/           # SQLAlchemy Database Models
│   │   └── database.py       # DB Session Initialization
│   ├── bucket/               # Generated static files/assets
│   ├── main.py               # FastAPI Application Entry Point
│   ├── requirements.txt      # Python Dependencies
│   └── .env                  # Environment Variables (Ignored in Git)
│
├── Frontend/
│   ├── admin/                # Admin Panel UI (Users, Queries, Dashboard)
│   ├── user/                 # User Portal UI (Studio, Auth, Profile)
│   │   ├── assets/           # CSS, JS, Images, and Icons
│   │   ├── components/       # Reusable Header and Footer HTML
│   │   └── ...
│
├── schema_tables.sql         # Raw SQL Database Schema reference
├── .gitignore                # Ignored files for version control
└── README.md                 # Project Documentation
```

---

## 🤝 Contributing
Contributions, issues, and feature requests are welcome! 
Feel free to check the [issues page](https://github.com/YOUR-USERNAME/YOUR-REPO-NAME/issues) if you want to contribute.

---

## 📄 License
This project is proprietary and intended for **Digital Naqsha Navees**. All rights reserved.

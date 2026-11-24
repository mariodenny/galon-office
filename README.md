# Office Gallon Tracker

A lightweight, mobile-first Flask web application for tracking office drinking-water gallon purchases and automatically managing the 3-person purchase rotation via QR code.

---

## Features

- **QR Code Access (`/admin/qr`)**: Printable sign and downloadable PNG QR code that links mobile cameras directly to the purchase recording form (`/purchase`) with no login barrier.
- **Fast Mobile Purchase Form (`/purchase`)**:
  - Select employee name from the database.
  - Server-generated timestamp in **Asia/Jakarta (WIB)** — never trusts device clocks.
  - Required gallon photo upload with extension, binary image verification (Pillow), unique filenames, and 5 MB upload limit.
  - Client + server duplicate-submission protection (single-use session form token + 60-second same-employee cooldown).
- **Live Rotation Dashboard (`/`)**:
  - Sequential rotation (`Denny → Employee 2 → Employee 3 → Denny`) computed strictly from actual purchase history (no separate counter to drift out of sync).
  - Highlights the **Next in Rotation** and **Most Recent Buyer**, each employee's last purchase timestamp, relative time elapsed, and overall purchase summary.
- **Purchase History (`/history` & `/history/<id>`)**:
  - Sorted newest-first with photo thumbnails, click-to-enlarge full-size modal preview, and individual purchase detail pages.
- **Employee Management (`/admin/employees`)**:
  - Rename initial seeded employees (`Denny`, `Employee 2`, `Employee 3`), add new employees, or activate/deactivate rotation members.

---

## Project Structure

```text
office_galon/
├── app.py                  # Flask application factory, routes, validation, rotation logic
├── config.py               # Environment-driven config with absolute storage paths & WIB timezone
├── db.py                   # SQLite connection helper, foreign key pragma, schema & seed init
├── wsgi.py                 # WSGI entry point exposing `application` for PythonAnywhere
├── requirements.txt        # Python dependencies
├── .env.example            # Template for environment variables
├── static/
│   ├── css/style.css       # Mobile-first custom styles & print stylesheet for QR sign
│   └── js/app.js           # Double-submit guard, live photo preview, and modal handler
├── templates/              # Bootstrap 5 Jinja2 templates
└── tests/                  # Automated unit & integration tests (Phases 1–4)
```

---

## Local Development Setup

### 1. Create a virtual environment and install dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure environment variables (optional locally)

```bash
cp .env.example .env
```

Edit `.env` if you want to customize `SECRET_KEY` or storage paths. By default, local persistent files are stored automatically using absolute paths under:
- Database: `<project_root>/data/gallon_tracker.db`
- Uploaded photos: `<project_root>/data/uploads/`

### 3. Run the application

```bash
flask --app app run --debug
# or
python app.py
```

Open `http://127.0.0.1:5000` in your browser:
- Visit `/admin/employees` to rename `Employee 2` and `Employee 3` to your coworkers' names.
- Visit `/admin/qr` to download or print the QR code sign for your water dispenser.

### 4. Run automated tests

```bash
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## PythonAnywhere Deployment Guide

Do **not** store the SQLite database or uploaded photos inside `/tmp` — temporary directories are wiped periodically. Keep persistent data in a dedicated directory under your `/home/<username>/` folder.

### Step 1: Upload or Clone the Code

Open a **Bash console** on PythonAnywhere (`<username>` is your PythonAnywhere username):

```bash
cd ~
git clone <your-repo-url> office_galon
# (Or upload the project files into /home/<username>/office_galon)

# Create a dedicated persistent storage directory outside temporary locations
mkdir -p ~/office_galon_data/uploads
```

### Step 2: Create Virtualenv & Install Dependencies

Still in the PythonAnywhere Bash console:

```bash
mkvirtualenv gallon-venv --python=/usr/bin/python3.10
pip install -r ~/office_galon/requirements.txt
```

### Step 3: Create the `.env` Configuration File

Generate a random secret key and create `/home/<username>/office_galon/.env`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Create `~/office_galon/.env`:

```ini
SECRET_KEY=<paste-generated-hex-key-here>
DATA_DIR=/home/<username>/office_galon_data
DATABASE_PATH=/home/<username>/office_galon_data/gallon_tracker.db
UPLOAD_FOLDER=/home/<username>/office_galon_data/uploads
APP_BASE_URL=https://<username>.pythonanywhere.com
```

*(Replace `<username>` with your actual PythonAnywhere username.)*

### Step 4: Create the Web App & Configure WSGI

1. In the PythonAnywhere dashboard, go to the **Web** tab and click **Add a new web app**.
2. Choose **Manual configuration** (do *not* pick the default "Flask" wizard, which overwrites files) and select **Python 3.10**.
3. Set **Source code** to:
   ```text
   /home/<username>/office_galon
   ```
4. Set **Virtualenv** to:
   ```text
   /home/<username>/.virtualenvs/gallon-venv
   ```
5. Click the **WSGI configuration file** link (`/var/www/<username>_pythonanywhere_com_wsgi.py`), replace its entire contents with the snippet below, and click **Save**:

```python
import os
import sys

project_home = '/home/<username>/office_galon'
if project_home not in sys.path:
    sys.path.insert(0, project_home)

# Explicit fallback environment configuration (also loaded from .env if present)
os.environ.setdefault('DATA_DIR', '/home/<username>/office_galon_data')
os.environ.setdefault('DATABASE_PATH', '/home/<username>/office_galon_data/gallon_tracker.db')
os.environ.setdefault('UPLOAD_FOLDER', '/home/<username>/office_galon_data/uploads')
# Uncomment if not using a .env file:
# os.environ['SECRET_KEY'] = 'replace-with-a-long-random-secret-key'

from wsgi import application  # noqa: E402
```

### Step 5: Configure Static Files (Ensuring Fast & Persistent Image Access)

Uploaded gallon photos are **already served automatically** by Flask via `/uploads/<filename>` out of `UPLOAD_FOLDER`. For best performance on PythonAnywhere, also add static file mappings in the **Web** tab under **Static files**:

| URL | Directory |
| :--- | :--- |
| `/static/` | `/home/<username>/office_galon/static` |
| `/uploads/` | `/home/<username>/office_galon_data/uploads` |

### Step 6: Reload & Print Your QR Sign

1. Click the green **Reload `<username>.pythonanywhere.com`** button in the **Web** tab.
2. Open `https://<username>.pythonanywhere.com/admin/employees` to verify or update the three employee names.
3. Open `https://<username>.pythonanywhere.com/admin/qr` to download or print the QR code and tape it next to the office water dispenser.


# TeamPulse – AI-Powered Cricket Team Management System

TeamPulse is a full-stack, AI-powered team management application built for cricket clubs, college teams, and sports academies. It helps managers and coaches manage player rosters, track batting/bowling/fielding statistics, schedule matches and results, monitor training attendance, and generate personalized AI performance analyses and training plans using **Google ADK + Gemini**.

> **Status**: Phase 4 (Match scheduling with conflict detection, playing squads, single-innings match results, cricket batting/bowling/fielding statistics, training & attendance, deterministic analytics, and React frontend integration).

---

## Technology Stack

- **Frontend**: React.js (Vite)
- **Backend**: Python 3.12 + FastAPI + Pydantic v2
- **AI Agent**: Google ADK + Gemini
- **Cloud Database**: AWS DynamoDB
- **Containerization & Registry**: Docker + Amazon ECR *(Phase 8)*
- **CI/CD**: Jenkins *(Phase 9)*
- **Cloud Hosting**: AWS EC2 *(Phase 10)*
- **Version Control**: GitHub (`https://github.com/SohamChaudha/teampulse.git`)

---

## Project Structure

```text
Teampulse/
├── .gitignore                  # Excludes .env*, .venv/, node_modules/, dist/, keys
├── .env.example                # Environment variable template (placeholders only)
├── README.md                   # Project overview and cross-platform setup guide
├── docs/
│   ├── architecture.md         # System architecture, auth cookies/CSRF, ADK flow
│   ├── database-design.md      # 8-table DynamoDB schema, keys, GSIs, access patterns
│   └── api-specification.md    # Planned REST API endpoints & RBAC matrix
├── backend/
│   ├── requirements.txt        # Pinned Python 3.12 dependencies
│   ├── app/
│   │   ├── main.py             # FastAPI application entrypoint (/health)
│   │   └── core/
│   │       └── config.py       # Environment-backed Pydantic Settings
│   └── tests/
│       └── test_health.py      # Health check smoke test
└── frontend/
    ├── package.json            # React + Vite dependencies
    ├── package-lock.json       # Locked npm dependency tree
    ├── index.html
    ├── vite.config.js
    └── src/
        ├── main.jsx
        └── App.jsx
```

---

## Prerequisites (Fresh Machine Setup)

Standardized versions across all development environments:

- **Python**: **3.12.x** (Recommended standard for both Ubuntu and Windows; do not install project dependencies globally)
- **Node.js & npm**: Node.js **20 LTS** or **22 LTS+** (with `npm 10+`)
- **Git**: `2.30+`

### Installing Python 3.12

- **Ubuntu / Linux**:
  If `python3.12` is not included in your Ubuntu release, install via `deadsnakes` PPA or `uv`:
  ```bash
  # Option A: Using uv (no sudo required)
  curl -LsSf https://astral.sh/uv/install.sh | sh
  uv python install 3.12

  # Option B: Using apt (Ubuntu 22.04/24.04)
  sudo apt update && sudo apt install -y python3.12 python3.12-venv
  ```
- **Windows**:
  Download and install **Python 3.12.x (64-bit)** from [python.org](https://www.python.org/downloads/release/python-3120/) (check *"Add python.exe to PATH"* and install the `py` launcher).

---

## Local Environment Setup

### 1. Clone the Repository

```bash
git clone https://github.com/SohamChaudha/teampulse.git
cd teampulse
```

### 2. Configure Environment Variables

Copy the template file and fill in local values (`.env` is gitignored and must **never** be committed):

- **Ubuntu / Linux**:
  ```bash
  cp .env.example .env
  ```
- **Windows (PowerShell)**:
  ```powershell
  Copy-Item .env.example .env
  ```

### 3. Backend Setup (Dedicated Python 3.12 Virtual Environment)

- **Ubuntu / Linux**:
  ```bash
  cd backend
  python3.12 -m venv .venv
  # Or, if Python 3.12 was installed via uv:
  # uv venv --python 3.12 .venv --seed
  source .venv/bin/activate
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  ```

- **Windows (PowerShell)**:
  ```powershell
  cd backend
  py -3.12 -m venv .venv
  .\.venv\Scripts\Activate.ps1
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  ```

- **Windows (CMD)**:
  ```cmd
  cd backend
  py -3.12 -m venv .venv
  .venv\Scripts\activate.bat
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  ```

### 4. Frontend Setup

```bash
cd frontend
npm ci
```

---

## Running & Testing Locally (Phase 4)

### 1. Provision Initial Admin / Manager (Manual CLI Step)

After copying `.env.example` to `.env` and setting a strong `JWT_SECRET_KEY` (at least 32 characters), provision your first Admin or Manager from inside `backend/` with `.venv` activated:

```bash
python -m app.scripts.bootstrap_admin --email admin@example.com --name "Club Admin" --role admin
```

### 2. Backend Tests & Dev Server

With `backend/.venv` activated inside `backend/`:

```bash
# Run automated tests
pytest -v

# Start FastAPI dev server (http://localhost:8000)
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Verify `http://localhost:8000/health` returns `{"status": "ok", ...}` and OpenAPI docs load at `http://localhost:8000/docs`.

### 3. Frontend Tests, Dev Server & Build

Inside `frontend/`:

```bash
# Run automated Vitest suite
npm test

# Start Vite dev server (http://localhost:5173)
npm run dev

# Production build check
npm run build
```

---

## Development Roadmap

1. **Phase 1**: Project structure, requirements and database design
2. **Phase 2**: React frontend and dashboard
3. **Phase 3**: FastAPI backend and player management
4. **Phase 4**: Match scheduling and statistics
5. **Phase 5**: Google ADK agent and its tools
6. **Phase 6**: AI training recommendations and analytics
7. **Phase 7**: AWS DynamoDB integration
8. **Phase 8**: Docker configuration
9. **Phase 9**: Jenkins CI/CD pipeline
10. **Phase 10**: AWS EC2 deployment and testing

# 🔨 DockerForge — AI-Powered Dockerfile Generator

> **An agentic AI tool that takes a GitHub repository URL, analyzes the codebase, and generates a working Dockerfile — one that actually builds and runs without errors.**

DockerForge is not just a text generator. It's an AI agent that **verifies its own output** by building the Docker image and confirming the container starts correctly. If the build fails, it reads the error, reasons about the fix, and retries — up to 3 times.

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────┐
│                   DockerForge UI                     │
│              (HTML/CSS/JavaScript)                   │
│                                                     │
│  ┌──────────┐  ┌──────────┐  ┌──────────────────┐  │
│  │ URL Input│──▶│ Pipeline │──▶│ Dockerfile View │  │
│  │   Form   │  │  Status  │  │ + Copy to Clip   │  │
│  └──────────┘  └──────────┘  └──────────────────┘  │
│        │              ▲                              │
│        │              │ (SSE - Real-time)            │
└────────┼──────────────┼─────────────────────────────┘
         │              │
         ▼              │
┌────────────────────────────────────────────────────┐
│              FastAPI Backend (Python)                │
│                                                     │
│  ┌────────────┐    ┌───────────┐    ┌───────────┐  │
│  │  POST      │    │ GET       │    │ GET       │  │
│  │ /api/      │    │ /api/     │    │ /api/jobs │  │
│  │ generate   │    │ stream/   │    │ /{job_id} │  │
│  └─────┬──────┘    │ {job_id}  │    └───────────┘  │
│        │           └───────────┘                    │
│        ▼                                            │
│  ┌──────────────────────────────────────────────┐  │
│  │           Agent Orchestrator (7-Step)          │  │
│  │                                                │  │
│  │  Step 1: Validate GitHub URL                   │  │
│  │  Step 2: Clone repository (git clone --depth 1)│  │
│  │  Step 3: Scan file structure & detect stack    │  │
│  │  Step 4: Generate Dockerfile (Gemini AI)       │  │
│  │  Step 5: Build image (docker build .)          │  │
│  │     └── On fail → LLM fixes → retry (max 3x)  │  │
│  │  Step 6: Run container (docker run -d)         │  │
│  │  Step 7: Display final Dockerfile              │  │
│  └──────────────────────────────────────────────┘  │
│        │                     │                      │
│        ▼                     ▼                      │
│  ┌───────────┐       ┌──────────────┐              │
│  │  Gemini   │       │   Docker     │              │
│  │  2.0 Flash│       │   Engine     │              │
│  │  (LLM)   │       │  (via socket)│              │
│  └───────────┘       └──────────────┘              │
└────────────────────────────────────────────────────┘
```

---

## 🧰 Tech Stack

| Layer | Technology | Why |
|-------|-----------|-----|
| **Frontend** | Vanilla HTML/CSS/JS | Zero build step, fast, no dependencies |
| **Backend** | Python + FastAPI | Async support, clean API design |
| **LLM** | Google Gemini 2.0 Flash | Free tier, fast inference, excellent code understanding |
| **Docker** | Docker CLI (subprocess) | Direct control over build/run with full output capture |
| **Streaming** | Server-Sent Events (SSE) | Real-time pipeline progress to the UI |
| **Deployment** | Docker + docker-compose | Self-contained, runs anywhere |

---

## 🚀 Setup Instructions

### Prerequisites
- **Docker** installed and running
- **Google Gemini API Key** — get one free at [Google AI Studio](https://aistudio.google.com/apikey)

### Option 1: Docker (Recommended)

```bash
# 1. Clone this repository
git clone https://github.com/YOUR_USERNAME/dockerforge.git
cd dockerforge

# 2. Create .env file with your API key
cp .env.example .env
# Edit .env and add your GEMINI_API_KEY

# 3. Build and run
docker build -t dockerforge .
docker run -d \
  --name dockerforge \
  -p 8000:8000 \
  -e GEMINI_API_KEY=your_key_here \
  -v /var/run/docker.sock:/var/run/docker.sock \
  dockerforge

# 4. Open http://localhost:8000
```

### Option 2: Docker Compose

```bash
# 1. Clone and configure
git clone https://github.com/YOUR_USERNAME/dockerforge.git
cd dockerforge
cp .env.example .env
# Edit .env and add your GEMINI_API_KEY

# 2. Run
docker compose up --build

# 3. Open http://localhost:8000
```

### Option 3: Manual (Development)

```bash
# 1. Clone
git clone https://github.com/YOUR_USERNAME/dockerforge.git
cd dockerforge

# 2. Create virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
# or: venv\Scripts\activate  # Windows

# 3. Install dependencies
pip install -r requirements.txt

# 4. Set environment variable
export GEMINI_API_KEY=your_key_here  # Linux/Mac
# or: set GEMINI_API_KEY=your_key_here  # Windows

# 5. Run
uvicorn backend.main:app --reload --port 8000

# 6. Open http://localhost:8000
```

---

## 🤖 LLM Provider

**Google Gemini 2.0 Flash** was chosen as the LLM for several reasons:

1. **Free tier available** — No cost for getting started
2. **Fast inference** — Responds in seconds, critical for the retry loop
3. **Strong code understanding** — Excellent at analyzing codebases and generating Docker configurations
4. **Structured output** — Follows Dockerfile formatting instructions reliably

The LLM is used in two places:
- **Dockerfile Generation**: Analyzes the repo structure, language, framework, and dependencies to generate an optimal Dockerfile
- **Error-Based Fixing**: When a build fails, the LLM reads the error output and the current Dockerfile, then produces a corrected version

---

## 📋 How It Works (7-Step Pipeline)

1. **Validate URL** — Ensures the input is a valid GitHub repository URL
2. **Clone Repository** — `git clone --depth 1` for fast, shallow cloning
3. **Scan Structure** — Walks the file tree, reads key config files, detects:
   - Programming language (Python, Node.js, Go, Rust, Java, Ruby, PHP, etc.)
   - Framework (Django, Flask, Express, Next.js, Spring Boot, etc.)
   - Package manager (pip, npm, yarn, cargo, maven, etc.)
   - Entry points (main.py, server.js, main.go, etc.)
4. **Generate Dockerfile** — Sends structured analysis to Gemini AI
5. **Build Image** — Runs `docker build .` and captures full output
   - On failure: Sends error + Dockerfile to LLM → gets fix → retries (max 3 attempts)
6. **Verify Container** — Runs `docker run -d` and checks the container status
7. **Display Result** — Shows the final working Dockerfile with syntax highlighting

---

## ⚠️ Known Limitations & Edge Cases

| Limitation | Details |
|-----------|---------|
| **Public repos only** | Private repositories require authentication (not implemented) |
| **Docker socket required** | The containerized version needs the host Docker socket mounted |
| **Large repos** | Very large repos (>1GB) may time out during cloning |
| **Complex builds** | Monorepo projects or those with complex build systems may need manual Dockerfile tweaking |
| **Database dependencies** | The generated Dockerfile won't include databases; those belong in docker-compose |
| **Runtime verification** | Container "success" means it starts without crashing; full HTTP health checks are not implemented |
| **Concurrent jobs** | Jobs are stored in-memory; restarting the server loses job history |
| **Rate limits** | Gemini API free tier has rate limits; heavy usage may be throttled |

---

## 📁 Project Structure

```
dockerforge/
├── Dockerfile              # Dockerize DockerForge itself
├── docker-compose.yml      # Docker Compose configuration
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template
├── .dockerignore           # Docker build exclusions
├── .gitignore              # Git exclusions
├── README.md               # This file
│
├── backend/
│   ├── __init__.py
│   ├── main.py             # FastAPI app, routes, SSE streaming
│   ├── agent.py            # 7-step pipeline orchestrator
│   ├── repo_scanner.py     # Git clone + file structure analysis
│   ├── llm_client.py       # Gemini API integration
│   └── docker_manager.py   # Docker build/run operations
│
└── frontend/
    ├── index.html           # Main page
    ├── style.css            # Premium dark theme
    └── script.js            # Client-side logic + SSE
```

---

## 📄 License

MIT License — feel free to use, modify, and distribute.

"""
DockerForge — FastAPI Application
AI-Powered Dockerfile Generator
"""

import asyncio
import json
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.agent import create_job, get_job, run_pipeline, subscribe, unsubscribe

# Load environment variables
load_dotenv()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events."""
    print("[DockerForge] Starting up...")
    yield
    print("[DockerForge] Shutting down...")


app = FastAPI(
    title="DockerForge",
    description="AI-Powered Dockerfile Generator",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- Models ----

class GenerateRequest(BaseModel):
    github_url: str


class GenerateResponse(BaseModel):
    job_id: str
    message: str


# ---- API Endpoints ----

@app.post("/api/generate", response_model=GenerateResponse)
async def generate_dockerfile(request: GenerateRequest):
    """Start the DockerForge pipeline for a GitHub repository."""
    if not request.github_url.strip():
        raise HTTPException(status_code=400, detail="GitHub URL is required.")

    job_id = create_job(request.github_url)

    # Run pipeline in background
    asyncio.create_task(run_pipeline(job_id))

    return GenerateResponse(
        job_id=job_id,
        message="Pipeline started. Connect to the SSE stream for real-time updates.",
    )


@app.get("/api/stream/{job_id}")
async def stream_events(job_id: str):
    """SSE endpoint for real-time pipeline updates."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    async def event_generator():
        queue: asyncio.Queue = asyncio.Queue()

        def callback(event_type: str, data: dict):
            try:
                queue.put_nowait((event_type, data))
            except Exception:
                pass

        subscribe(job_id, callback)

        # Send initial state
        yield f"event: job_state\ndata: {json.dumps(job.to_dict())}\n\n"

        try:
            while True:
                try:
                    event_type, data = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield f"event: {event_type}\ndata: {json.dumps(data)}\n\n"

                    if event_type == "job_complete":
                        break
                except asyncio.TimeoutError:
                    # Send keepalive
                    yield f"event: keepalive\ndata: {{}}\n\n"
        finally:
            unsubscribe(job_id, callback)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/jobs/{job_id}")
async def get_job_status(job_id: str):
    """Get current job status."""
    job = get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return job.to_dict()


# ---- Serve Frontend ----

# Mount static files
frontend_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
if os.path.exists(frontend_dir):
    app.mount("/static", StaticFiles(directory=frontend_dir), name="static")


@app.get("/", response_class=HTMLResponse)
async def serve_frontend():
    """Serve the frontend HTML."""
    index_path = os.path.join(frontend_dir, "index.html")
    if os.path.exists(index_path):
        with open(index_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read())
    return HTMLResponse(content="<h1>DockerForge</h1><p>Frontend not found.</p>")


# ---- Health Check ----

@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": "DockerForge"}

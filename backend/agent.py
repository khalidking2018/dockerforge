"""
Agent — The agentic orchestrator implementing the 7-step DockerForge pipeline.
"""

import asyncio
import time
import uuid
import os

def detect_project_root(repo_path: str) -> str:
    """
    If the repository is nested (e.g. the actual project is inside a single subdirectory),
    return the path to that subdirectory. Otherwise return repo_path.
    """
    # Check if there are common project files at the root
    try:
        root_files = os.listdir(repo_path)
    except Exception:
        return repo_path

    project_indicators = {
        "package.json", "requirements.txt", "go.mod", "Cargo.toml", 
        "pom.xml", "build.gradle", "Gemfile", "composer.json"
    }
    
    # If any project indicator is at the root, it's already the project root
    if any(f in project_indicators for f in root_files):
        return repo_path
        
    # Find all subdirectories, excluding hidden ones (like .git, .github)
    subdirs = [
        d for d in root_files 
        if os.path.isdir(os.path.join(repo_path, d)) and not d.startswith(".")
    ]
    
    # If there is exactly one subdirectory, check if we should go deeper
    if len(subdirs) == 1:
        nested_path = os.path.join(repo_path, subdirs[0])
        return detect_project_root(nested_path)
        
    return repo_path
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Callable

from backend.repo_scanner import clone_repository, scan_repository, cleanup_repo
from backend.llm_client import generate_dockerfile, fix_dockerfile
from backend.docker_manager import write_dockerfile, build_image, run_container, cleanup


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class PipelineStep:
    name: str
    status: StepStatus = StepStatus.PENDING
    message: str = ""
    detail: str = ""


@dataclass
class Job:
    id: str
    github_url: str
    status: str = "running"
    steps: list = field(default_factory=list)
    dockerfile: str = ""
    error: str = ""
    repo_path: str = ""
    image_tag: str = ""
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "github_url": self.github_url,
            "status": self.status,
            "steps": [
                {"name": s.name, "status": s.status.value,
                 "message": s.message, "detail": s.detail}
                for s in self.steps
            ],
            "dockerfile": self.dockerfile,
            "error": self.error,
        }


# In-memory job store
_jobs: dict[str, Job] = {}
# Event callbacks per job
_event_callbacks: dict[str, list[Callable]] = {}


def create_job(github_url: str) -> str:
    """Create a new pipeline job. Returns the job ID."""
    job_id = uuid.uuid4().hex[:12]
    job = Job(
        id=job_id,
        github_url=github_url,
        steps=[
            PipelineStep(name="Validating URL"),
            PipelineStep(name="Cloning Repository"),
            PipelineStep(name="Scanning File Structure"),
            PipelineStep(name="Generating Dockerfile"),
            PipelineStep(name="Building Docker Image"),
            PipelineStep(name="Verifying Container"),
            PipelineStep(name="Complete"),
        ],
    )
    _jobs[job_id] = job
    _event_callbacks[job_id] = []
    return job_id


def get_job(job_id: str) -> Optional[Job]:
    return _jobs.get(job_id)


def subscribe(job_id: str, callback: Callable) -> None:
    if job_id in _event_callbacks:
        _event_callbacks[job_id].append(callback)


def unsubscribe(job_id: str, callback: Callable) -> None:
    if job_id in _event_callbacks:
        try:
            _event_callbacks[job_id].remove(callback)
        except ValueError:
            pass


def _emit(job_id: str, event_type: str, data: dict) -> None:
    """Send event to all subscribers."""
    for cb in _event_callbacks.get(job_id, []):
        try:
            cb(event_type, data)
        except Exception:
            pass


def _update_step(job: Job, step_idx: int, status: StepStatus,
                 message: str = "", detail: str = "") -> None:
    """Update a step and emit event."""
    step = job.steps[step_idx]
    step.status = status
    step.message = message
    step.detail = detail
    _emit(job.id, "step_update", {
        "step_index": step_idx,
        "name": step.name,
        "status": status.value,
        "message": message,
        "detail": detail,
    })


MAX_RETRIES = 3


async def run_pipeline(job_id: str) -> None:
    """Execute the full DockerForge pipeline."""
    job = _jobs.get(job_id)
    if not job:
        return

    raw_repo_path = None
    repo_path = None
    image_tag = None

    try:
        # ---- Step 0: Validate URL ----
        _update_step(job, 0, StepStatus.RUNNING, "Validating GitHub URL...")
        url = job.github_url.strip()
        if not url or "github.com" not in url.lower():
            _update_step(job, 0, StepStatus.FAILED, "Invalid GitHub URL. Must be a public GitHub repository.")
            job.status = "failed"
            job.error = "Invalid GitHub URL."
            _emit(job_id, "job_complete", job.to_dict())
            return
        _update_step(job, 0, StepStatus.SUCCESS, "URL validated successfully.")

        # ---- Step 1: Clone Repository ----
        _update_step(job, 1, StepStatus.RUNNING, "Cloning repository...")
        try:
            raw_repo_path = await asyncio.to_thread(clone_repository, url)
            repo_path = detect_project_root(raw_repo_path)
            job.repo_path = repo_path
            _update_step(job, 1, StepStatus.SUCCESS, f"Repository cloned successfully.")
        except Exception as e:
            _update_step(job, 1, StepStatus.FAILED, f"Clone failed: {str(e)}")
            job.status = "failed"
            job.error = str(e)
            _emit(job_id, "job_complete", job.to_dict())
            return

        # ---- Step 2: Scan File Structure ----
        _update_step(job, 2, StepStatus.RUNNING, "Scanning file structure...")
        try:
            analysis = await asyncio.to_thread(scan_repository, repo_path)
            langs = ", ".join(analysis["detected_languages"]) or "Unknown"
            frameworks = ", ".join(analysis["detected_frameworks"]) or "None detected"
            pkg_mgr = analysis["package_manager"] or "None"
            scan_summary = (
                f"Detected: {langs} | Frameworks: {frameworks} | "
                f"Package Manager: {pkg_mgr} | Files: {analysis['total_files']}"
            )
            _update_step(job, 2, StepStatus.SUCCESS, scan_summary,
                         detail=f"Entry points: {', '.join(analysis['entry_points'][:5]) or 'auto-detect'}")
        except Exception as e:
            _update_step(job, 2, StepStatus.FAILED, f"Scan failed: {str(e)}")
            job.status = "failed"
            job.error = str(e)
            _emit(job_id, "job_complete", job.to_dict())
            return

        # ---- Step 3: Generate Dockerfile ----
        _update_step(job, 3, StepStatus.RUNNING, "Generating Dockerfile with AI...")
        try:
            dockerfile_content = await asyncio.to_thread(generate_dockerfile, analysis)
            job.dockerfile = dockerfile_content
            await asyncio.to_thread(write_dockerfile, repo_path, dockerfile_content)
            _update_step(job, 3, StepStatus.SUCCESS, "Dockerfile generated.",
                         detail=f"{len(dockerfile_content.splitlines())} lines")
        except Exception as e:
            _update_step(job, 3, StepStatus.FAILED, f"Generation failed: {str(e)}")
            job.status = "failed"
            job.error = str(e)
            _emit(job_id, "job_complete", job.to_dict())
            return

        # ---- Step 4: Build Docker Image (with retries) ----
        build_success = False
        last_error = ""

        for attempt in range(1, MAX_RETRIES + 1):
            _update_step(
                job, 4, StepStatus.RUNNING,
                f"Building Docker image (attempt {attempt}/{MAX_RETRIES})..."
            )

            build_result = await asyncio.to_thread(build_image, repo_path)
            image_tag = build_result["image_tag"]
            job.image_tag = image_tag

            if build_result["success"]:
                build_success = True
                _update_step(job, 4, StepStatus.SUCCESS,
                             f"Image built successfully on attempt {attempt}.",
                             detail=f"Tag: {image_tag}")
                break
            else:
                last_error = build_result["output"]
                _emit(job_id, "build_error", {
                    "attempt": attempt,
                    "error": last_error[-1500:],
                })

                if attempt < MAX_RETRIES:
                    _update_step(
                        job, 4, StepStatus.RUNNING,
                        f"Build failed (attempt {attempt}). AI is analyzing the error and fixing..."
                    )
                    # Ask LLM to fix
                    try:
                        fixed_dockerfile = await asyncio.to_thread(
                            fix_dockerfile,
                            job.dockerfile,
                            last_error,
                            analysis,
                            attempt,
                        )
                        job.dockerfile = fixed_dockerfile
                        await asyncio.to_thread(write_dockerfile, repo_path, fixed_dockerfile)
                        _emit(job_id, "dockerfile_updated", {
                            "attempt": attempt + 1,
                            "dockerfile": fixed_dockerfile,
                        })
                    except Exception as e:
                        _update_step(job, 4, StepStatus.FAILED,
                                     f"LLM fix failed: {str(e)}")
                        break

        if not build_success:
            _update_step(job, 4, StepStatus.FAILED,
                         f"Build failed after {MAX_RETRIES} attempts.",
                         detail=last_error[-500:])
            job.status = "failed"
            job.error = f"Build failed after {MAX_RETRIES} attempts."
            # Still show the last Dockerfile
            _update_step(job, 5, StepStatus.SKIPPED, "Skipped — build failed.")
            _update_step(job, 6, StepStatus.FAILED, "Pipeline failed.")
            _emit(job_id, "job_complete", job.to_dict())
            return

        # ---- Step 5: Verify Container ----
        _update_step(job, 5, StepStatus.RUNNING, "Starting container and verifying...")
        try:
            run_result = await asyncio.to_thread(run_container, image_tag)
            if run_result["success"]:
                _update_step(job, 5, StepStatus.SUCCESS,
                             "Container verified successfully!",
                             detail=run_result["output"][:500])
            else:
                _update_step(job, 5, StepStatus.FAILED,
                             "Container verification failed.",
                             detail=run_result["output"][:500])
                # Don't fail the whole pipeline — the Dockerfile might still be useful
        except Exception as e:
            _update_step(job, 5, StepStatus.FAILED, f"Verification error: {str(e)}")

        # ---- Step 6: Complete ----
        job.status = "completed"
        _update_step(job, 6, StepStatus.SUCCESS,
                     "Pipeline complete! Your Dockerfile is ready.")
        _emit(job_id, "job_complete", job.to_dict())

    except Exception as e:
        job.status = "failed"
        job.error = str(e)
        _emit(job_id, "job_complete", job.to_dict())

    finally:
        # Cleanup cloned repo (prefer raw_repo_path to clean the entire temp folder)
        cleanup_path = raw_repo_path or repo_path
        if cleanup_path:
            try:
                await asyncio.to_thread(cleanup_repo, cleanup_path)
            except Exception:
                pass

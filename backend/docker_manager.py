"""
Docker Manager — Build and run Docker images/containers programmatically.
"""

import os
import subprocess
import time
import uuid
from pathlib import Path
from typing import Optional


# Timeout for docker build (5 minutes)
BUILD_TIMEOUT = 300
# Timeout for docker run health check (30 seconds)
RUN_TIMEOUT = 30


def write_dockerfile(repo_path: str, dockerfile_content: str) -> str:
    """Write a Dockerfile to the repository root. Returns the path."""
    dockerfile_path = os.path.join(repo_path, "Dockerfile")
    Path(dockerfile_path).write_text(dockerfile_content, encoding="utf-8")
    return dockerfile_path


def build_image(repo_path: str, tag: Optional[str] = None) -> dict:
    """
    Build a Docker image from the Dockerfile in repo_path.
    Returns dict with: success (bool), output (str), image_tag (str).
    """
    if tag is None:
        tag = f"dockerforge-{uuid.uuid4().hex[:8]}"

    try:
        result = subprocess.run(
            ["docker", "build", "-t", tag, "."],
            cwd=repo_path,
            capture_output=True,
            text=True,
            timeout=BUILD_TIMEOUT,
        )
        output = result.stdout + "\n" + result.stderr
        return {
            "success": result.returncode == 0,
            "output": output,
            "image_tag": tag,
            "return_code": result.returncode,
        }
    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "output": f"Docker build timed out after {BUILD_TIMEOUT} seconds.",
            "image_tag": tag,
            "return_code": -1,
        }
    except FileNotFoundError:
        return {
            "success": False,
            "output": "Docker is not installed or not found in PATH.",
            "image_tag": tag,
            "return_code": -1,
        }
    except Exception as e:
        return {
            "success": False,
            "output": f"Unexpected error during build: {str(e)}",
            "image_tag": tag,
            "return_code": -1,
        }


def run_container(image_tag: str) -> dict:
    """
    Run a container from the built image and verify it starts successfully.
    Returns dict with: success (bool), output (str), container_id (str).
    """
    container_name = f"dockerforge-run-{uuid.uuid4().hex[:8]}"

    try:
        # Run container in detached mode
        result = subprocess.run(
            [
                "docker", "run",
                "-d",
                "--name", container_name,
                image_tag,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            return {
                "success": False,
                "output": f"Failed to start container:\n{result.stderr}",
                "container_id": None,
            }

        container_id = result.stdout.strip()

        # Wait briefly for container to start
        time.sleep(3)

        # Check if container is still running
        inspect = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Status}}", container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )

        status = inspect.stdout.strip()

        # Get container logs
        logs_result = subprocess.run(
            ["docker", "logs", container_name],
            capture_output=True,
            text=True,
            timeout=10,
        )
        logs = logs_result.stdout + "\n" + logs_result.stderr

        # Consider it a success if the container is running OR exited with code 0
        if status == "running":
            return {
                "success": True,
                "output": f"Container is running (status: {status}).\n\nLogs:\n{logs[:2000]}",
                "container_id": container_id,
            }
        elif status == "exited":
            # Check exit code
            exit_code_result = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.ExitCode}}", container_name],
                capture_output=True,
                text=True,
                timeout=10,
            )
            exit_code = exit_code_result.stdout.strip()
            if exit_code == "0":
                return {
                    "success": True,
                    "output": f"Container exited successfully (code 0).\n\nLogs:\n{logs[:2000]}",
                    "container_id": container_id,
                }
            else:
                return {
                    "success": False,
                    "output": f"Container exited with code {exit_code}.\n\nLogs:\n{logs[:2000]}",
                    "container_id": container_id,
                }
        else:
            return {
                "success": False,
                "output": f"Container status: {status}.\n\nLogs:\n{logs[:2000]}",
                "container_id": container_id,
            }

    except subprocess.TimeoutExpired:
        return {
            "success": False,
            "output": "Container run timed out.",
            "container_id": None,
        }
    except Exception as e:
        return {
            "success": False,
            "output": f"Error running container: {str(e)}",
            "container_id": None,
        }


def cleanup(image_tag: Optional[str] = None, container_name: Optional[str] = None) -> None:
    """Clean up containers and images."""
    try:
        if container_name:
            subprocess.run(
                ["docker", "rm", "-f", container_name],
                capture_output=True, timeout=15,
            )
        if image_tag:
            subprocess.run(
                ["docker", "rmi", "-f", image_tag],
                capture_output=True, timeout=15,
            )
    except Exception:
        pass


def cleanup_by_prefix(prefix: str = "dockerforge-") -> None:
    """Remove all containers and images with the dockerforge prefix."""
    try:
        # Stop and remove containers
        result = subprocess.run(
            ["docker", "ps", "-a", "--filter", f"name={prefix}", "-q"],
            capture_output=True, text=True, timeout=10,
        )
        container_ids = result.stdout.strip().split("\n")
        for cid in container_ids:
            if cid.strip():
                subprocess.run(["docker", "rm", "-f", cid.strip()],
                               capture_output=True, timeout=10)
    except Exception:
        pass

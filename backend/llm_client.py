"""
LLM Client — Groq & Google Gemini API integration for Dockerfile generation and error fixing.
"""

import os
import json
import re
import time
import httpx
from google import genai
from google.genai import types


# Groq fallback chain — tries each in order if rate-limited
GROQ_MODEL_CHAIN = [
    "llama-3.3-70b-versatile",
    "mixtral-8x7b-32768",
    "llama-3.1-8b-instant",
]

# Gemini fallback chain — tries each in order if rate-limited
GEMINI_MODEL_CHAIN = [
    "gemini-2.0-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]

MAX_RETRIES = 3
BASE_DELAY = 15  # seconds


def _get_gemini_client() -> genai.Client:
    """Create a Gemini client using the API key from environment."""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise ValueError("GEMINI_API_KEY environment variable is not set.")
    return genai.Client(api_key=api_key)


def _call_groq_api(model: str, system_instruction: str, prompt: str, temperature: float = 0.3) -> str:
    """Call Groq Chat Completions API directly."""
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise ValueError("GROQ_API_KEY environment variable is not set.")

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": prompt}
        ],
        "temperature": temperature,
        "max_tokens": 4096,
    }

    with httpx.Client(timeout=60.0) as client:
        response = client.post("https://api.groq.com/openai/v1/chat/completions", json=payload, headers=headers)
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]


SYSTEM_INSTRUCTION = """You are DockerForge, an expert DevOps AI that generates production-ready Dockerfiles.

Rules:
1. Analyze the repository structure, language, framework, and dependencies carefully.
2. Choose the most appropriate base image (prefer slim/alpine variants for smaller images).
3. Use multi-stage builds when beneficial (e.g., for compiled languages like Go, Rust, Java).
4. Follow Docker best practices: layer caching, minimal layers, non-root user, .dockerignore awareness.
5. Always set a proper WORKDIR.
6. Expose the correct port based on the application config.
7. Use a proper CMD or ENTRYPOINT that actually starts the application.
8. If you detect a database dependency (e.g., PostgreSQL, Redis), note it but do NOT include it in the Dockerfile — it belongs in docker-compose.
9. For Node.js: use npm ci for production if package-lock.json is present, otherwise use npm install, copy package*.json first for caching.
10. For Python: use pip install --no-cache-dir, copy requirements first for caching.
11. For Go: use multi-stage build with golang builder and scratch/distroless for runtime.
12. For Java/Maven/Gradle: use multi-stage build.
13. Do NOT reference or COPY files that do not exist in the repository structure (like a custom nginx.conf or start script). If a custom configuration is absolutely necessary, write it inline in the Dockerfile (e.g. using RUN echo '...' > nginx.conf) rather than assuming it exists.

IMPORTANT: Return ONLY the Dockerfile content inside a code block. No explanation outside the code block.
Format your response EXACTLY as:
```dockerfile
<your dockerfile content here>
```
"""

FIX_SYSTEM_INSTRUCTION = """You are DockerForge, an expert DevOps AI that fixes broken Dockerfiles.

You will be given:
1. The current Dockerfile that failed to build
2. The build error output
3. The repository structure

Analyze the error carefully and fix the Dockerfile. Common issues include:
- Wrong base image or version
- Missing system dependencies (apt-get install)
- Wrong file paths or COPY commands
- Missing build steps
- Wrong CMD/ENTRYPOINT
- Permission issues

IMPORTANT: Return ONLY the fixed Dockerfile content inside a code block. No explanation outside the code block.
Format your response EXACTLY as:
```dockerfile
<your fixed dockerfile content here>
```
"""


def _call_with_retry(system_instruction: str, prompt: str, temperature: float = 0.3) -> str:
    """Call active LLM API with model fallback and retry on rate limits."""
    groq_api_key = os.environ.get("GROQ_API_KEY")
    gemini_api_key = os.environ.get("GEMINI_API_KEY")

    if gemini_api_key and gemini_api_key.strip():
        print("[LLM] Using Gemini API backend...")
        client = _get_gemini_client()
        last_error = None

        for model in GEMINI_MODEL_CHAIN:
            for attempt in range(MAX_RETRIES):
                try:
                    response = client.models.generate_content(
                        model=model,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            temperature=temperature,
                            max_output_tokens=4096,
                        ),
                        contents=prompt,
                    )
                    return response.text
                except Exception as e:
                    last_error = e
                    error_str = str(e)
                    if "429" in error_str or "RESOURCE_EXHAUSTED" in error_str:
                        if attempt < MAX_RETRIES - 1:
                            delay = BASE_DELAY * (attempt + 1)
                            print(f"[LLM] Gemini rate limited on {model}, retrying in {delay}s (attempt {attempt + 1})...")
                            time.sleep(delay)
                            continue
                        else:
                            print(f"[LLM] Gemini model {model} exhausted, trying next model...")
                            break  # Try next model
                    else:
                        raise  # Non-rate-limit error, raise immediately
        raise RuntimeError(f"All Gemini models exhausted. Last error: {last_error}")

    elif groq_api_key and groq_api_key.strip():
        print("[LLM] Using Groq API backend...")
        last_error = None
        for model in GROQ_MODEL_CHAIN:
            for attempt in range(MAX_RETRIES):
                try:
                    return _call_groq_api(model, system_instruction, prompt, temperature)
                except Exception as e:
                    last_error = e
                    error_str = str(e)
                    
                    # Determine if it's a rate limit (429)
                    is_rate_limit = False
                    if isinstance(e, httpx.HTTPStatusError):
                        if e.response.status_code == 429:
                            is_rate_limit = True
                    elif "429" in error_str or "RESOURCE_EXHAUSTED" in error_str or "rate limit" in error_str.lower():
                        is_rate_limit = True

                    if is_rate_limit:
                        if attempt < MAX_RETRIES - 1:
                            delay = BASE_DELAY * (attempt + 1)
                            print(f"[LLM] Groq rate limited on {model}, retrying in {delay}s (attempt {attempt + 1})...")
                            time.sleep(delay)
                            continue
                        else:
                            print(f"[LLM] Groq model {model} exhausted, trying next model...")
                            break  # Try next model
                    else:
                        raise  # Raise other errors immediately
        raise RuntimeError(f"All Groq models exhausted. Last error: {last_error}")

    else:
        raise ValueError("Neither GROQ_API_KEY nor GEMINI_API_KEY environment variable is set in `.env`.")


def generate_dockerfile(repo_analysis: dict) -> str:
    """Generate a Dockerfile based on repository analysis."""
    prompt = f"""Generate a Dockerfile for this repository:

## Repository Analysis
{json.dumps(repo_analysis, indent=2)}

Generate the best possible Dockerfile for this project. Remember to return ONLY the Dockerfile in a code block."""

    response_text = _call_with_retry(SYSTEM_INSTRUCTION, prompt, temperature=0.3)
    return _extract_dockerfile(response_text)


def fix_dockerfile(
    current_dockerfile: str,
    build_error: str,
    repo_analysis: dict,
    attempt: int,
) -> str:
    """Fix a Dockerfile based on build error output."""
    prompt = f"""Fix this Dockerfile that failed to build.

## Attempt {attempt} of 3

## Current Dockerfile
```dockerfile
{current_dockerfile}
```

## Build Error
```
{build_error[-3000:]}
```

## Repository Structure
{json.dumps(repo_analysis, indent=2)}

Analyze the error and return a FIXED Dockerfile. Return ONLY the Dockerfile in a code block."""

    response_text = _call_with_retry(FIX_SYSTEM_INSTRUCTION, prompt, temperature=0.4)
    return _extract_dockerfile(response_text)


def _extract_dockerfile(response_text: str) -> str:
    """Extract Dockerfile content from LLM response."""
    # Try to find content in ```dockerfile ... ``` block
    pattern = r"```(?:dockerfile|Dockerfile|docker)?\s*\n(.*?)```"
    match = re.search(pattern, response_text, re.DOTALL)
    if match:
        return match.group(1).strip()
    # Fallback: return the raw text stripped
    return response_text.strip()

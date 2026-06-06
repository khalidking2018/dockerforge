"""
Repository Scanner — Clone and analyze GitHub repositories.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional


# File-size cap for reading config files (64 KB)
MAX_FILE_READ_SIZE = 65_536

# Key files that reveal language / framework / dependencies
KEY_FILES = {
    # Python
    "requirements.txt", "Pipfile", "pyproject.toml", "setup.py", "setup.cfg",
    "poetry.lock", "Pipfile.lock", "manage.py", "app.py", "main.py", "wsgi.py",
    # Node.js
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "tsconfig.json", ".nvmrc", "next.config.js", "next.config.mjs",
    "nuxt.config.js", "nuxt.config.ts", "vite.config.js", "vite.config.ts",
    "angular.json", "svelte.config.js",
    # Go
    "go.mod", "go.sum", "main.go",
    # Rust
    "Cargo.toml", "Cargo.lock",
    # Java / Kotlin
    "pom.xml", "build.gradle", "build.gradle.kts", "settings.gradle",
    "settings.gradle.kts", "gradlew",
    # Ruby
    "Gemfile", "Gemfile.lock", "Rakefile", "config.ru",
    # PHP
    "composer.json", "composer.lock", "artisan",
    # .NET / C#
    "*.csproj", "*.fsproj", "*.sln", "Program.cs", "Startup.cs",
    # Docker (existing)
    "Dockerfile", "docker-compose.yml", "docker-compose.yaml",
    ".dockerignore",
    # Config
    ".env", ".env.example", ".env.sample", "Procfile", "Makefile",
    "nginx.conf", "default.conf",
}


def clone_repository(github_url: str, dest_dir: Optional[str] = None) -> str:
    """Clone a public GitHub repository. Returns the path to the cloned directory."""
    if dest_dir is None:
        dest_dir = tempfile.mkdtemp(prefix="dockerforge_")

    # Normalise URL
    url = github_url.strip().rstrip("/")
    if not url.endswith(".git"):
        url += ".git"

    try:
        subprocess.run(
            ["git", "clone", "--depth", "1", url, dest_dir],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.CalledProcessError as exc:
        raise RuntimeError(f"Failed to clone repository: {exc.stderr}") from exc
    except subprocess.TimeoutExpired:
        raise RuntimeError("Cloning timed out after 120 seconds.")

    return dest_dir


def scan_repository(repo_path: str) -> dict:
    """Scan a cloned repository and produce a structured analysis."""
    repo = Path(repo_path)
    analysis: dict = {
        "file_tree": [],
        "detected_languages": [],
        "detected_frameworks": [],
        "package_manager": None,
        "entry_points": [],
        "key_files_content": {},
        "has_existing_dockerfile": False,
        "existing_dockerfile_content": None,
        "total_files": 0,
    }

    # ---- walk the tree (skip .git, node_modules, __pycache__, .venv, vendor) ----
    skip_dirs = {".git", "node_modules", "__pycache__", ".venv", "venv",
                 "vendor", ".idea", ".vscode", "dist", "build", ".next", "target"}

    all_extensions: dict[str, int] = {}

    for root, dirs, files in os.walk(repo_path):
        # prune
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        rel_root = os.path.relpath(root, repo_path)
        if rel_root == ".":
            rel_root = ""

        for f in files:
            analysis["total_files"] += 1
            rel_path = os.path.join(rel_root, f) if rel_root else f
            analysis["file_tree"].append(rel_path)

            # Extension stats
            ext = Path(f).suffix.lower()
            if ext:
                all_extensions[ext] = all_extensions.get(ext, 0) + 1

            # Read key files
            if f in KEY_FILES or _matches_glob(f, KEY_FILES):
                full = os.path.join(root, f)
                try:
                    content = Path(full).read_text(errors="replace")[:MAX_FILE_READ_SIZE]
                    analysis["key_files_content"][rel_path] = content
                except Exception:
                    pass

    # ---- Detect language ----
    lang_map = {
        ".py": "Python", ".js": "JavaScript", ".ts": "TypeScript",
        ".go": "Go", ".rs": "Rust", ".java": "Java", ".kt": "Kotlin",
        ".rb": "Ruby", ".php": "PHP", ".cs": "C#", ".cpp": "C++",
        ".c": "C", ".swift": "Swift", ".dart": "Dart", ".ex": "Elixir",
        ".exs": "Elixir", ".scala": "Scala", ".r": "R",
    }
    for ext, count in sorted(all_extensions.items(), key=lambda x: -x[1]):
        lang = lang_map.get(ext)
        if lang and lang not in analysis["detected_languages"]:
            analysis["detected_languages"].append(lang)

    # ---- Detect framework & package manager ----
    key_basenames = {os.path.basename(k) for k in analysis["key_files_content"]}

    # Python
    if "requirements.txt" in key_basenames:
        analysis["package_manager"] = "pip"
    if "pyproject.toml" in key_basenames:
        content = _get_content(analysis, "pyproject.toml")
        if "poetry" in content:
            analysis["package_manager"] = "poetry"
        elif "flit" in content:
            analysis["package_manager"] = "flit"
        else:
            analysis["package_manager"] = analysis["package_manager"] or "pip"
    if "Pipfile" in key_basenames:
        analysis["package_manager"] = "pipenv"

    # Python frameworks
    req_content = _get_content(analysis, "requirements.txt") + _get_content(analysis, "pyproject.toml")
    if "django" in req_content.lower():
        analysis["detected_frameworks"].append("Django")
    if "flask" in req_content.lower():
        analysis["detected_frameworks"].append("Flask")
    if "fastapi" in req_content.lower():
        analysis["detected_frameworks"].append("FastAPI")
    if "streamlit" in req_content.lower():
        analysis["detected_frameworks"].append("Streamlit")

    # Node.js
    if "package.json" in key_basenames:
        analysis["package_manager"] = analysis["package_manager"] or "npm"
        pkg = _get_content(analysis, "package.json")
        if "next" in pkg.lower():
            analysis["detected_frameworks"].append("Next.js")
        if "react" in pkg.lower() and "Next.js" not in analysis["detected_frameworks"]:
            analysis["detected_frameworks"].append("React")
        if "vue" in pkg.lower():
            analysis["detected_frameworks"].append("Vue.js")
        if "angular" in pkg.lower() or "angular.json" in key_basenames:
            analysis["detected_frameworks"].append("Angular")
        if "express" in pkg.lower():
            analysis["detected_frameworks"].append("Express.js")
        if "nestjs" in pkg.lower() or "@nestjs" in pkg.lower():
            analysis["detected_frameworks"].append("NestJS")
        if "svelte" in pkg.lower():
            analysis["detected_frameworks"].append("Svelte")
        if "nuxt" in pkg.lower():
            analysis["detected_frameworks"].append("Nuxt.js")

    if "yarn.lock" in key_basenames:
        analysis["package_manager"] = "yarn"
    if "pnpm-lock.yaml" in key_basenames:
        analysis["package_manager"] = "pnpm"

    # Go
    if "go.mod" in key_basenames:
        analysis["package_manager"] = "go modules"
        if "gin" in _get_content(analysis, "go.mod"):
            analysis["detected_frameworks"].append("Gin")
        if "echo" in _get_content(analysis, "go.mod"):
            analysis["detected_frameworks"].append("Echo")

    # Rust
    if "Cargo.toml" in key_basenames:
        analysis["package_manager"] = "cargo"
        if "actix" in _get_content(analysis, "Cargo.toml"):
            analysis["detected_frameworks"].append("Actix")
        if "rocket" in _get_content(analysis, "Cargo.toml"):
            analysis["detected_frameworks"].append("Rocket")

    # Java
    if "pom.xml" in key_basenames:
        analysis["package_manager"] = "maven"
        if "spring" in _get_content(analysis, "pom.xml").lower():
            analysis["detected_frameworks"].append("Spring Boot")
    if "build.gradle" in key_basenames or "build.gradle.kts" in key_basenames:
        analysis["package_manager"] = "gradle"

    # Ruby
    if "Gemfile" in key_basenames:
        analysis["package_manager"] = "bundler"
        if "rails" in _get_content(analysis, "Gemfile").lower():
            analysis["detected_frameworks"].append("Ruby on Rails")

    # PHP
    if "composer.json" in key_basenames:
        analysis["package_manager"] = "composer"
        if "laravel" in _get_content(analysis, "composer.json").lower():
            analysis["detected_frameworks"].append("Laravel")

    # ---- Entry points ----
    common_entries = [
        "main.py", "app.py", "manage.py", "wsgi.py", "server.py", "index.js",
        "server.js", "app.js", "main.go", "cmd/main.go", "src/main.rs",
        "src/main/java", "index.ts", "server.ts", "app.ts",
    ]
    for entry in common_entries:
        matches = [f for f in analysis["file_tree"] if f.endswith(entry)]
        analysis["entry_points"].extend(matches)

    # ---- Existing Dockerfile ----
    for f in analysis["file_tree"]:
        if os.path.basename(f).lower() == "dockerfile":
            analysis["has_existing_dockerfile"] = True
            try:
                content = Path(os.path.join(repo_path, f)).read_text(errors="replace")
                analysis["existing_dockerfile_content"] = content[:MAX_FILE_READ_SIZE]
            except Exception:
                pass
            break

    # Trim file_tree to first 200 entries for LLM context
    if len(analysis["file_tree"]) > 200:
        analysis["file_tree"] = analysis["file_tree"][:200] + [
            f"... and {len(analysis['file_tree']) - 200} more files"
        ]

    return analysis


def cleanup_repo(repo_path: str) -> None:
    """Remove cloned repository directory."""
    try:
        shutil.rmtree(repo_path, ignore_errors=True)
    except Exception:
        pass


def _get_content(analysis: dict, filename: str) -> str:
    """Get content of a key file by basename."""
    for key, val in analysis["key_files_content"].items():
        if os.path.basename(key) == filename:
            return val
    return ""


def _matches_glob(filename: str, patterns: set) -> bool:
    """Check if filename matches any glob-like pattern (only * prefix)."""
    for p in patterns:
        if p.startswith("*"):
            if filename.endswith(p[1:]):
                return True
    return False

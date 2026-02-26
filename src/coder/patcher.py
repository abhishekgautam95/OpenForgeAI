from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable
from uuid import uuid4


DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_MODEL = "llama3.2"
BACKUP_ROOT_DIRNAME = ".openforgeai_backups"


class PatcherError(Exception):
    """Base error for patch generation and application."""


class DiffGenerationError(PatcherError):
    """Raised when LLM diff generation fails."""


class PatchApplyError(PatcherError):
    """Raised when patch application fails."""


class BackupError(PatcherError):
    """Raised when backup or restore operations fail."""


def _build_unified_diff_prompt(issue_body: str, file_context: str) -> str:
    return (
        "You are a senior software engineer.\n"
        "Task: fix the issue using the provided file context.\n\n"
        "RULES (STRICT):\n"
        "1. Output MUST be a valid unified diff only.\n"
        "2. Do NOT output full files.\n"
        "3. Do NOT output explanations.\n"
        "4. Do NOT wrap output in markdown fences.\n"
        "5. Use standard headers: diff --git, ---, +++, @@.\n\n"
        "ISSUE BODY:\n"
        f"{issue_body}\n\n"
        "FILE CONTEXT:\n"
        f"{file_context}\n"
    )


def _normalize_diff_output(raw_output: str) -> str:
    text = raw_output.strip()
    if text.startswith("```"):
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        text = "\n".join(lines).strip()
    if "\n--- " not in f"\n{text}" or "\n+++ " not in f"\n{text}":
        raise DiffGenerationError("LLM output is not a valid unified diff.")
    return text + ("\n" if not text.endswith("\n") else "")


def request_suggested_fix(
    issue_body: str,
    file_context: str,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
    timeout_seconds: int = 120,
) -> str:
    """
    Request a unified diff patch from local Ollama using issue + selected file context.
    """
    if not issue_body.strip():
        raise DiffGenerationError("issue_body cannot be empty.")
    if not file_context.strip():
        raise DiffGenerationError("file_context cannot be empty.")

    payload = {
        "model": model,
        "prompt": _build_unified_diff_prompt(issue_body=issue_body, file_context=file_context),
        "stream": False,
        "options": {"temperature": 0.1},
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        ollama_url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise DiffGenerationError(f"Ollama HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise DiffGenerationError(f"Unable to reach Ollama at {ollama_url}: {exc}") from exc
    except TimeoutError as exc:
        raise DiffGenerationError("Ollama request timed out.") from exc

    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise DiffGenerationError("Invalid JSON response from Ollama.") from exc

    raw_output = parsed.get("response", "")
    if not isinstance(raw_output, str) or not raw_output.strip():
        raise DiffGenerationError("Ollama returned empty diff output.")
    return _normalize_diff_output(raw_output)


def _safe_relative_path(repo_root: Path, candidate: Path) -> Path:
    resolved = (repo_root / candidate).resolve()
    try:
        return resolved.relative_to(repo_root)
    except ValueError as exc:
        raise BackupError(f"Patch references path outside repository: {candidate}") from exc


def _extract_touched_files(diff_content: str) -> list[Path]:
    files: list[Path] = []
    seen: set[Path] = set()
    for line in diff_content.splitlines():
        if not (line.startswith("+++ ") or line.startswith("--- ")):
            continue
        path_token = line[4:].strip()
        if path_token == "/dev/null":
            continue
        if path_token.startswith("a/") or path_token.startswith("b/"):
            path_token = path_token[2:]
        path = Path(path_token)
        if path not in seen:
            seen.add(path)
            files.append(path)
    return files


def create_backup(repo_path: str | Path, target_files: Iterable[Path]) -> Path:
    """
    Backup the current state of patch-targeted files before patch application.
    """
    repo_root = Path(repo_path).expanduser().resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        raise BackupError(f"Invalid repository path: {repo_root}")

    backup_root = repo_root / BACKUP_ROOT_DIRNAME
    backup_root.mkdir(parents=True, exist_ok=True)

    backup_id = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}"
    backup_dir = backup_root / backup_id
    files_backup_dir = backup_dir / "files"
    files_backup_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, dict[str, bool]] = {"files": {}}
    for rel in target_files:
        safe_rel = _safe_relative_path(repo_root, rel)
        source = repo_root / safe_rel
        key = safe_rel.as_posix()
        exists = source.exists() and source.is_file()
        manifest["files"][key] = {"existed": exists}
        if exists:
            dest = files_backup_dir / safe_rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)

    (backup_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8"
    )
    return backup_dir


def restore_backup(repo_path: str | Path, backup_dir: str | Path) -> None:
    """
    Restore files from a previously created backup directory.
    """
    repo_root = Path(repo_path).expanduser().resolve()
    backup = Path(backup_dir).expanduser().resolve()
    manifest_path = backup / "manifest.json"
    files_backup_dir = backup / "files"

    if not manifest_path.exists():
        raise BackupError(f"Backup manifest missing: {manifest_path}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files_info = manifest.get("files", {})
    if not isinstance(files_info, dict):
        raise BackupError(f"Invalid backup manifest: {manifest_path}")

    for key, info in files_info.items():
        rel = Path(key)
        target_rel = _safe_relative_path(repo_root, rel)
        target = repo_root / target_rel
        existed = bool(info.get("existed", False))
        backup_file = files_backup_dir / target_rel

        if existed:
            if not backup_file.exists():
                raise BackupError(f"Missing backup file for restore: {backup_file}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_file, target)
        else:
            if target.exists() and target.is_file():
                target.unlink()


def apply_patch(repo_path: str | Path, diff_content: str) -> Path:
    """
    Apply a unified diff to the repository using git apply, with pre-apply backup.

    Returns:
        Path to backup directory for potential rollback.
    """
    repo_root = Path(repo_path).expanduser().resolve()
    if not repo_root.exists() or not repo_root.is_dir():
        raise PatchApplyError(f"Invalid repository path: {repo_root}")
    if not diff_content.strip():
        raise PatchApplyError("diff_content cannot be empty.")

    normalized_diff = _normalize_diff_output(diff_content)
    touched_files = _extract_touched_files(normalized_diff)
    backup_dir = create_backup(repo_root, touched_files)

    diff_file = Path(tempfile.mkstemp(prefix="openforgeai_patch_", suffix=".diff")[1])
    try:
        diff_file.write_text(normalized_diff, encoding="utf-8")
        result = subprocess.run(
            ["git", "-C", str(repo_root), "apply", "--whitespace=nowarn", str(diff_file)],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            restore_backup(repo_root, backup_dir)
            raise PatchApplyError(
                "Patch apply failed and rollback completed. "
                f"Backup retained at: {backup_dir}. "
                f"git apply error: {(result.stderr or '').strip() or 'unknown'}"
            )
    except FileNotFoundError as exc:
        restore_backup(repo_root, backup_dir)
        raise PatchApplyError("git is not installed or not available in PATH.") from exc
    finally:
        diff_file.unlink(missing_ok=True)

    return backup_dir

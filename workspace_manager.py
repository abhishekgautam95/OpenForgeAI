from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable


MAX_FILE_SIZE_BYTES = 100 * 1024


class WorkspaceError(Exception):
    """Base exception for workspace operations."""


class CloneError(WorkspaceError):
    """Raised when cloning fails."""


class FileContextError(WorkspaceError):
    """Raised when reading file context fails."""


class WorkspaceManager:
    """Manage isolated repository workspaces with safe file-context extraction."""

    def __init__(self, base_temp_dir: str | Path | None = None) -> None:
        if base_temp_dir is None:
            self.base_temp_dir = Path(tempfile.gettempdir())
        else:
            self.base_temp_dir = Path(base_temp_dir).expanduser().resolve()
            self.base_temp_dir.mkdir(parents=True, exist_ok=True)

    def clone_repository(self, repo_url: str) -> Path:
        """
        Shallow-clone a repository into a unique temporary directory.

        Returns:
            Path to the cloned repository.
        """
        if not repo_url or not repo_url.strip():
            raise CloneError("Repository URL cannot be empty.")

        workspace_root = Path(
            tempfile.mkdtemp(prefix="openforgeai_repo_", dir=str(self.base_temp_dir))
        )
        repo_path = workspace_root / "repo"

        cmd = ["git", "clone", "--depth", "1", repo_url, str(repo_path)]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            shutil.rmtree(workspace_root, ignore_errors=True)
            stderr = (result.stderr or "").strip()
            lower_err = stderr.lower()
            if "repository not found" in lower_err or "authentication failed" in lower_err:
                raise CloneError(
                    "Clone failed: repository not found or private access denied."
                ) from None
            if "could not resolve host" in lower_err or "invalid" in lower_err:
                raise CloneError("Clone failed: invalid repository URL or network issue.") from None
            raise CloneError(f"Clone failed: {stderr or 'unknown git error'}") from None

        return repo_path

    def cleanup_workspace(self, repo_path: str | Path) -> None:
        """Remove the workspace root for a cloned repository path."""
        repo = Path(repo_path).expanduser().resolve()
        workspace_root = repo.parent
        if workspace_root.exists():
            shutil.rmtree(workspace_root, ignore_errors=True)


def get_file_context(
    repo_path: str | Path,
    file_list: Iterable[str | Path],
    max_file_size: int = MAX_FILE_SIZE_BYTES,
) -> str:
    """
    Read only requested files from a repository and return formatted context.

    Guardrails:
    - Reads only paths listed in file_list
    - Prevents path traversal outside repo_path
    - Skips files larger than max_file_size
    """
    root = Path(repo_path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise FileContextError(f"Invalid repository path: {root}")

    if max_file_size <= 0:
        raise FileContextError("max_file_size must be positive.")

    sections: list[str] = []
    for raw_path in file_list:
        rel_path = Path(raw_path)
        abs_path = (root / rel_path).resolve()

        try:
            abs_path.relative_to(root)
        except ValueError as exc:
            raise FileContextError(f"Path traversal blocked: {rel_path}") from exc

        if not abs_path.exists():
            raise FileContextError(f"Requested file does not exist: {rel_path}")
        if not abs_path.is_file():
            raise FileContextError(f"Requested path is not a file: {rel_path}")

        size = abs_path.stat().st_size
        if size > max_file_size:
            raise FileContextError(
                f"File too large ({size} bytes > {max_file_size} bytes): {rel_path}"
            )

        try:
            content = abs_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise FileContextError(f"Unable to decode as UTF-8: {rel_path}") from exc

        sections.append(f"### File: {rel_path.as_posix()}\n{content}")

    return "\n\n".join(sections)

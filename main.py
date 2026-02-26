from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from src.bridge.github_pr import create_draft_pr_flow
from src.coder.patcher import apply_patch, request_suggested_fix
from workspace_manager import WorkspaceManager, get_file_context


GITHUB_API_BASE = "https://api.github.com"
DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_OLLAMA_MODEL = "llama3.2"


class OrchestratorError(Exception):
    """Raised for orchestration-level failures."""


def _validate_github_token(token: str) -> None:
    stripped = token.strip()
    if not stripped:
        raise OrchestratorError("GitHub token is empty.")

    placeholders = {
        "your_token",
        "github_token",
        "token",
        "<token>",
        "gh_token",
    }
    if stripped.lower() in placeholders or "your_token" in stripped.lower():
        raise OrchestratorError(
            "Placeholder token detected. Provide a real GitHub PAT (not 'YOUR_TOKEN')."
        )


def _normalize_repo_input(repo: str) -> tuple[str, str]:
    """
    Returns:
        (repo_slug owner/name, clone_url)
    """
    text = repo.strip()
    if not text:
        raise OrchestratorError("Repository input cannot be empty.")

    if text.startswith("http://") or text.startswith("https://"):
        url = text
        if url.endswith(".git"):
            slug = url.rsplit("/", 2)[-2] + "/" + url.rsplit("/", 1)[-1][:-4]
        else:
            slug = "/".join(url.rstrip("/").split("/")[-2:])
        clone_url = url if url.endswith(".git") else f"{url.rstrip('/')}.git"
        return slug, clone_url

    if text.startswith("git@github.com:"):
        path = text.split("git@github.com:", 1)[1]
        slug = path[:-4] if path.endswith(".git") else path
        clone_url = text if text.endswith(".git") else f"{text}.git"
        return slug, clone_url

    if "/" not in text:
        raise OrchestratorError("Use repo as 'owner/name' or a git URL.")
    slug = text[:-4] if text.endswith(".git") else text
    return slug, f"https://github.com/{slug}.git"


def _github_get_issue(repo_slug: str, issue_id: str, github_token: str | None) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "OpenForgeAI",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if github_token:
        headers["Authorization"] = f"Bearer {github_token}"

    url = f"{GITHUB_API_BASE}/repos/{repo_slug}/issues/{issue_id}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        if exc.code == 401:
            raise OrchestratorError(
                "GitHub authentication failed (401 Bad credentials). "
                "Use a valid PAT with repo access and pass it via --github-token or GITHUB_TOKEN."
            ) from exc
        raise OrchestratorError(f"Issue fetch failed ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise OrchestratorError(f"Unable to reach GitHub API: {exc}") from exc
    except TimeoutError as exc:
        raise OrchestratorError("GitHub API request timed out.") from exc
    try:
        payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise OrchestratorError("GitHub issue response is not valid JSON.") from exc

    if "pull_request" in payload:
        raise OrchestratorError(f"Issue #{issue_id} is a pull request, not a normal issue.")
    return payload


def _list_repo_files(repo_path: Path) -> list[str]:
    result = subprocess.run(
        ["git", "-C", str(repo_path), "ls-files"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OrchestratorError(
            f"Failed to list repo files: {(result.stderr or '').strip() or 'unknown'}"
        )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _select_candidate_files(
    issue_title: str,
    issue_body: str,
    repo_files: list[str],
    max_files: int,
    ollama_url: str,
    model: str,
) -> list[str]:
    if not repo_files:
        raise OrchestratorError("Repository has no tracked files.")

    sample = "\n".join(repo_files[:3000])
    prompt = (
        "Select the most relevant files to fix the issue.\n"
        "Return ONLY a JSON array of file paths.\n"
        f"Max files: {max_files}\n\n"
        "Issue title:\n"
        f"{issue_title}\n\n"
        "Issue body:\n"
        f"{issue_body}\n\n"
        "Repository files:\n"
        f"{sample}\n"
    )
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.0},
    }
    req = urllib.request.Request(
        ollama_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            raw = resp.read().decode("utf-8")
        response_text = json.loads(raw).get("response", "").strip()
        selected = json.loads(response_text)
        if not isinstance(selected, list):
            raise ValueError("not list")
        cleaned: list[str] = []
        for item in selected:
            if isinstance(item, str) and item in repo_files and item not in cleaned:
                cleaned.append(item)
            if len(cleaned) >= max_files:
                break
        if cleaned:
            return cleaned
    except (
        urllib.error.URLError,
        urllib.error.HTTPError,
        json.JSONDecodeError,
        ValueError,
        TimeoutError,
    ):
        pass

    # Deterministic fallback if model output is unusable.
    words = {w for w in re.split(r"[^a-zA-Z0-9_]+", f"{issue_title} {issue_body}".lower()) if w}
    scored: list[tuple[int, str]] = []
    for path in repo_files:
        token_hits = sum(1 for token in words if token and token in path.lower())
        if token_hits > 0:
            scored.append((token_hits, path))
    scored.sort(reverse=True)
    if scored:
        return [path for _, path in scored[:max_files]]
    return repo_files[:max_files]


def _change_summary(repo_path: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_path), "diff", "--stat"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise OrchestratorError(
            f"Unable to generate change summary: {(result.stderr or '').strip() or 'unknown'}"
        )
    summary = (result.stdout or "").strip()
    return summary or "Code changes applied."


def run_flow(args: argparse.Namespace) -> str:
    token = args.github_token or os.getenv("GITHUB_TOKEN")
    if not token:
        raise OrchestratorError("GitHub token required. Pass --github-token or set GITHUB_TOKEN.")
    _validate_github_token(token)

    repo_slug, clone_url = _normalize_repo_input(args.repo)
    issue = _github_get_issue(repo_slug, args.issue_id, token)
    issue_title = issue.get("title", "").strip() or f"Issue {args.issue_id}"
    issue_body = issue.get("body", "").strip() or "(No issue body provided.)"

    manager = WorkspaceManager(base_temp_dir=args.workspace_root)
    repo_path = manager.clone_repository(clone_url)

    try:
        files = _list_repo_files(repo_path)
        target_files = _select_candidate_files(
            issue_title=issue_title,
            issue_body=issue_body,
            repo_files=files,
            max_files=args.max_files,
            ollama_url=args.ollama_url,
            model=args.ollama_model,
        )
        context = get_file_context(repo_path=repo_path, file_list=target_files)
        patch = request_suggested_fix(
            issue_body=f"{issue_title}\n\n{issue_body}",
            file_context=context,
            model=args.ollama_model,
            ollama_url=args.ollama_url,
        )
        apply_patch(repo_path=repo_path, diff_content=patch)
        summary = _change_summary(repo_path)
        pr_url = create_draft_pr_flow(
            repo_path=repo_path,
            issue_id=args.issue_id,
            issue_title=issue_title,
            issue_body=issue_body,
            change_summary=summary,
            github_token=token,
        )
        return pr_url
    finally:
        if not args.keep_workspace:
            manager.cleanup_workspace(repo_path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OpenForgeAI Control Center")
    parser.add_argument("--repo", required=True, help="GitHub repo: owner/name or clone URL")
    parser.add_argument("--issue-id", required=True, help="GitHub issue number/id")
    parser.add_argument("--github-token", default=None, help="GitHub token (or env GITHUB_TOKEN)")
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_URL, help="Ollama generate endpoint")
    parser.add_argument("--ollama-model", default=DEFAULT_OLLAMA_MODEL, help="Ollama model name")
    parser.add_argument("--max-files", type=int, default=5, help="Max files for context extraction")
    parser.add_argument(
        "--workspace-root",
        default=None,
        help="Optional workspace root directory for temporary clones",
    )
    parser.add_argument(
        "--keep-workspace",
        action="store_true",
        help="Keep cloned workspace after run (for debugging).",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    try:
        pr_url = run_flow(args)
    except Exception as exc:
        print(f"[OpenForgeAI] ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"[OpenForgeAI] Draft PR created: {pr_url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

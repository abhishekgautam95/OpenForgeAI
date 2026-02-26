from __future__ import annotations

import json
import re
import subprocess
import urllib.error
import urllib.request
from pathlib import Path


DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/generate"
DEFAULT_MODEL = "llama3.2"
GITHUB_API_BASE = "https://api.github.com"
PROTECTED_BRANCHES = {"main", "master"}


class PRBridgeError(Exception):
    """Base exception for PR bridge operations."""


class GitCommandError(PRBridgeError):
    """Raised when git command execution fails."""


class GitHubAPIError(PRBridgeError):
    """Raised when GitHub API calls fail."""


class SafetyRuleError(PRBridgeError):
    """Raised when a strict safety rule is violated."""


def _run_git(repo_path: Path, args: list[str]) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo_path), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise GitCommandError(
            f"git {' '.join(args)} failed: {(result.stderr or '').strip() or 'unknown'}"
        )
    return (result.stdout or "").strip()


def _sanitize_issue_id(issue_id: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", issue_id.strip()).strip("-").lower()
    if not cleaned:
        raise PRBridgeError("issue_id cannot be empty.")
    return cleaned


def build_fix_branch_name(issue_id: str) -> str:
    return f"fix/{_sanitize_issue_id(issue_id)}"


def _parse_github_repo_slug(remote_url: str) -> str:
    url = remote_url.strip()
    if url.endswith(".git"):
        url = url[:-4]

    if url.startswith("git@github.com:"):
        slug = url.split("git@github.com:", 1)[1]
    elif "github.com/" in url:
        slug = url.split("github.com/", 1)[1]
    else:
        raise PRBridgeError(f"Remote is not a GitHub URL: {remote_url}")

    if "/" not in slug:
        raise PRBridgeError(f"Invalid GitHub remote URL: {remote_url}")
    return slug


def _github_request(method: str, url: str, token: str, payload: dict | None = None) -> dict:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
        "User-Agent": "OpenForgeAI",
    }
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise GitHubAPIError(f"GitHub API error ({exc.code}): {detail}") from exc
    except urllib.error.URLError as exc:
        raise GitHubAPIError(f"GitHub API unreachable: {exc}") from exc

    try:
        return json.loads(body) if body else {}
    except json.JSONDecodeError as exc:
        raise GitHubAPIError("Invalid JSON returned by GitHub API.") from exc


def get_default_branch(repo_path: str | Path) -> str:
    repo = Path(repo_path).expanduser().resolve()
    symref = _run_git(repo, ["symbolic-ref", "refs/remotes/origin/HEAD"])
    # e.g. origin/main
    branch = symref.rsplit("/", 1)[-1]
    if not branch:
        raise PRBridgeError("Unable to detect default branch from origin/HEAD.")
    return branch


def create_remote_fix_branch(repo_path: str | Path, issue_id: str, github_token: str) -> str:
    """
    Create branch `fix/<issue-id>` through GitHub API, based on remote default branch HEAD.
    Also checks out local branch tracking `origin/fix/<issue-id>`.
    """
    repo = Path(repo_path).expanduser().resolve()
    if not repo.exists():
        raise PRBridgeError(f"Invalid repo path: {repo}")

    branch_name = build_fix_branch_name(issue_id)
    if branch_name in PROTECTED_BRANCHES or branch_name.startswith("main"):
        raise SafetyRuleError("Branch safety guard failed.")

    remote_url = _run_git(repo, ["remote", "get-url", "origin"])
    slug = _parse_github_repo_slug(remote_url)
    default_branch = get_default_branch(repo)
    default_ref = f"heads/{default_branch}"

    ref_data = _github_request(
        "GET",
        f"{GITHUB_API_BASE}/repos/{slug}/git/ref/{default_ref}",
        token=github_token,
    )
    base_sha = ref_data.get("object", {}).get("sha")
    if not base_sha:
        raise GitHubAPIError("Could not resolve default branch SHA.")

    try:
        _github_request(
            "POST",
            f"{GITHUB_API_BASE}/repos/{slug}/git/refs",
            token=github_token,
            payload={"ref": f"refs/heads/{branch_name}", "sha": base_sha},
        )
    except GitHubAPIError as exc:
        # If branch already exists, continue.
        if "Reference already exists" not in str(exc):
            raise

    _run_git(repo, ["fetch", "origin", branch_name])
    _run_git(repo, ["checkout", "-B", branch_name, f"origin/{branch_name}"])
    return branch_name


def commit_and_push_changes(
    repo_path: str | Path,
    issue_id: str,
    commit_message: str | None = None,
) -> str:
    """
    Commit all local tracked/untracked changes and push to fix/<issue-id>.
    Never pushes to protected branches.
    """
    repo = Path(repo_path).expanduser().resolve()
    branch_name = build_fix_branch_name(issue_id)

    if branch_name in PROTECTED_BRANCHES:
        raise SafetyRuleError("Direct push to protected branch is blocked.")

    current_branch = _run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"])
    if current_branch != branch_name:
        raise SafetyRuleError(
            f"Refusing to commit on '{current_branch}'. Expected '{branch_name}'."
        )

    _run_git(repo, ["add", "-A"])
    status = _run_git(repo, ["status", "--porcelain"])
    if not status:
        raise GitCommandError("No changes to commit.")

    msg = commit_message or f"fix: resolve {issue_id}"
    _run_git(repo, ["commit", "-m", msg])
    _run_git(repo, ["push", "-u", "origin", branch_name])
    return branch_name


def generate_pr_description(
    issue_body: str,
    change_summary: str,
    model: str = DEFAULT_MODEL,
    ollama_url: str = DEFAULT_OLLAMA_URL,
) -> str:
    """
    Ask Ollama for PR description text from issue + applied change summary.
    """
    if not issue_body.strip():
        raise PRBridgeError("issue_body cannot be empty.")
    if not change_summary.strip():
        raise PRBridgeError("change_summary cannot be empty.")

    prompt = (
        "You are writing a concise GitHub Pull Request description.\n"
        "Return plain markdown only.\n"
        "Include sections: Summary, Root Cause, Changes, Testing, Risks.\n"
        "Keep it concise and practical.\n\n"
        "Issue:\n"
        f"{issue_body}\n\n"
        "Applied Changes:\n"
        f"{change_summary}\n"
    )

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2},
    }
    req = urllib.request.Request(
        ollama_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise PRBridgeError(f"Ollama HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise PRBridgeError(f"Unable to reach Ollama: {exc}") from exc
    except TimeoutError as exc:
        raise PRBridgeError("Ollama request timed out while generating PR description.") from exc

    parsed = json.loads(body)
    desc = parsed.get("response", "").strip()
    if not desc:
        raise PRBridgeError("Ollama returned empty PR description.")
    return desc


def open_draft_pull_request(
    repo_path: str | Path,
    issue_id: str,
    issue_title: str,
    pr_description: str,
    github_token: str,
    base_branch: str | None = None,
) -> str:
    """
    Open a Draft PR. This function always enforces draft=true.

    Returns:
        PR HTML URL.
    """
    repo = Path(repo_path).expanduser().resolve()
    remote_url = _run_git(repo, ["remote", "get-url", "origin"])
    slug = _parse_github_repo_slug(remote_url)

    branch_name = build_fix_branch_name(issue_id)
    base = base_branch or get_default_branch(repo)

    if base in PROTECTED_BRANCHES:
        # Base can be main/master for PR target; this is safe and expected.
        pass
    if branch_name in PROTECTED_BRANCHES:
        raise SafetyRuleError("Head branch cannot be protected branch.")

    title = f"fix({issue_id}): {issue_title}".strip()
    footer = "\n\nCreated by OpenForgeAI - Please review, Abhishek!"
    body = f"{pr_description.strip()}{footer}"

    payload = {
        "title": title,
        "head": branch_name,
        "base": base,
        "body": body,
        "draft": True,
        "maintainer_can_modify": True,
    }
    pr_data = _github_request(
        "POST",
        f"{GITHUB_API_BASE}/repos/{slug}/pulls",
        token=github_token,
        payload=payload,
    )
    pr_url = pr_data.get("html_url")
    if not pr_url:
        raise GitHubAPIError("GitHub did not return PR URL.")
    return pr_url


def create_draft_pr_flow(
    repo_path: str | Path,
    issue_id: str,
    issue_title: str,
    issue_body: str,
    change_summary: str,
    github_token: str,
) -> str:
    """
    End-to-end helper:
    1. Create/fetch remote fix/<issue-id> branch via GitHub API
    2. Commit + push local changes to that branch
    3. Generate PR description via Ollama
    4. Open Draft PR with required footer text
    """
    repo = Path(repo_path).expanduser().resolve()
    branch = create_remote_fix_branch(repo, issue_id=issue_id, github_token=github_token)
    commit_and_push_changes(repo, issue_id=issue_id)
    pr_desc = generate_pr_description(issue_body=issue_body, change_summary=change_summary)
    return open_draft_pull_request(
        repo_path=repo,
        issue_id=issue_id,
        issue_title=issue_title,
        pr_description=pr_desc,
        github_token=github_token,
        base_branch=get_default_branch(repo),
    )

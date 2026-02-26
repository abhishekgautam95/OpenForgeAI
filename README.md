# OpenForgeAI

OpenForgeAI is a Python automation tool that takes a GitHub issue and produces a draft pull request with AI-generated code changes.

## What It Does

1. Fetches issue details from GitHub.
2. Clones the target repository into an isolated temporary workspace.
3. Selects likely relevant files.
4. Requests a unified diff patch from a local Ollama model.
5. Applies the patch with automatic backup and rollback safety.
6. Creates and pushes a fix branch.
7. Opens a draft PR on GitHub.

## Architecture

- `main.py`: Orchestration and CLI entrypoint.
- `workspace_manager.py`: Safe repository cloning and file context extraction.
- `src/coder/patcher.py`: Diff generation, backup, patch apply, rollback.
- `src/bridge/github_pr.py`: Branch creation, commit/push, draft PR API flow.

## Requirements

- Python 3.10+
- `git` installed and available in `PATH`
- GitHub token with `repo` scope
- Local Ollama server running (default endpoint: `http://127.0.0.1:11434/api/generate`)

## Quick Start

```bash
git clone https://github.com/abhishekgautam95/OpenForgeAI.git
cd OpenForgeAI
export GITHUB_TOKEN="your_github_pat"
python3 main.py \
  --repo owner/repo \
  --issue-id 123 \
  --ollama-model llama3.2
```

## CLI Reference

```text
--repo            GitHub repo slug (owner/name) or clone URL (required)
--issue-id        GitHub issue number/id (required)
--github-token    GitHub PAT (optional if GITHUB_TOKEN env var is set)
--ollama-url      Ollama generate endpoint (default: http://127.0.0.1:11434/api/generate)
--ollama-model    Ollama model name (default: llama3.2)
--max-files       Maximum files to include in context (default: 5)
--workspace-root  Optional temp workspace root path
--keep-workspace  Keep cloned workspace for debugging
```

## Safety Notes

- Patch application creates backups under `.openforgeai_backups/`.
- On patch failure, rollback is automatically attempted.
- Direct pushes to protected branches are blocked in PR bridge logic.

## Limitations

- No test suite is bundled yet.
- No packaging metadata is defined yet (`pyproject.toml` pending).
- Network/API access is required for GitHub and Ollama.

## License

No license file is currently included. Add one (for example MIT) before public distribution.

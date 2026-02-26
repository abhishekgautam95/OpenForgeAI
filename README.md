<div align="center">

# 🔥 OpenForgeAI

**Turn GitHub Issues into Draft Pull Requests — Powered by Local AI**

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Ollama](https://img.shields.io/badge/Ollama-Local%20LLM-000000?logo=ollama&logoColor=white)](https://ollama.com/)
[![GitHub](https://img.shields.io/badge/GitHub-API%20v3-181717?logo=github&logoColor=white)](https://docs.github.com/en/rest)
[![Version](https://img.shields.io/badge/version-0.1.0-blue)](#changelog)
[![License](https://img.shields.io/badge/license-TBD-lightgrey)](#license)

---

*OpenForgeAI is a Python-based automation tool that reads a GitHub issue, reasons about the codebase using a local Ollama model, generates a unified diff patch, and opens a draft pull request — all in a single command.*

</div>

---

## 📋 Table of Contents

- [Features](#-features)
- [How It Works](#-how-it-works)
- [Architecture](#-architecture)
- [Prerequisites](#-prerequisites)
- [Installation](#-installation)
- [Quick Start](#-quick-start)
- [CLI Reference](#-cli-reference)
- [Configuration](#-configuration)
- [Safety & Guardrails](#-safety--guardrails)
- [Project Structure](#-project-structure)
- [Contributing](#-contributing)
- [Roadmap](#-roadmap)
- [License](#-license)

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| 🎯 **Issue-Driven** | Reads issue title and body directly from the GitHub API |
| 🧠 **AI-Powered Patching** | Uses a local Ollama model to generate unified diff patches |
| 🔒 **Safe Workspaces** | Clones repos into isolated temp directories; never touches your local checkout |
| 🔄 **Automatic Rollback** | Creates backups before patching; rolls back on failure |
| 🚀 **Draft PR Creation** | Pushes a fix branch and opens a draft PR automatically |
| 🛡️ **Protected Branch Guard** | Blocks direct pushes to protected branches |
| 📂 **Smart File Selection** | AI-driven or deterministic fallback to pick the most relevant files |

---

## 🔄 How It Works

```
┌──────────────┐     ┌──────────────────┐     ┌────────────────┐
│  GitHub Issue │────▶│  Clone & Analyze  │────▶│  Select Files  │
└──────────────┘     └──────────────────┘     └───────┬────────┘
                                                      │
                                                      ▼
┌──────────────┐     ┌──────────────────┐     ┌────────────────┐
│   Draft PR   │◀────│  Apply Patch     │◀────│  Generate Diff │
└──────────────┘     └──────────────────┘     └────────────────┘
```

1. **Fetch** — Retrieves the issue details (title + body) from the GitHub API.
2. **Clone** — Shallow-clones the target repository into an isolated temporary workspace.
3. **Select** — Uses the Ollama model to identify the most relevant files (with a deterministic keyword-based fallback).
4. **Generate** — Sends the issue context and file contents to the Ollama model to produce a unified diff patch.
5. **Patch** — Applies the diff with automatic backup and rollback safety.
6. **Push** — Creates a fix branch, commits the changes, and pushes to origin.
7. **PR** — Opens a draft pull request on GitHub linking back to the original issue.

---

## 🏗️ Architecture

```
OpenForgeAI/
├── main.py                  # Orchestration engine & CLI entrypoint
├── workspace_manager.py     # Safe repo cloning & file-context extraction
├── src/
│   ├── __init__.py
│   ├── coder/
│   │   └── patcher.py       # Diff generation, backup, patch apply, rollback
│   └── bridge/
│       └── github_pr.py     # Branch creation, commit/push, draft PR API flow
├── CHANGELOG.md
├── CONTRIBUTING.md
├── VERSION
└── .gitignore
```

| Module | Responsibility |
|--------|---------------|
| `main.py` | CLI parsing, GitHub issue retrieval, orchestration of the full issue→PR pipeline |
| `workspace_manager.py` | Isolated workspace lifecycle, path-traversal protection, file-context builder |
| `src/coder/patcher.py` | Ollama prompt construction, diff parsing, safe patch application with rollback |
| `src/bridge/github_pr.py` | Git branch operations, commit/push flow, GitHub draft PR creation via API |

---

## 📦 Prerequisites

| Requirement | Details |
|-------------|---------|
| **Python** | 3.10 or higher |
| **Git** | Installed and available in `PATH` |
| **GitHub Token** | Personal Access Token (PAT) with `repo` scope |
| **Ollama** | Running locally (default: `http://127.0.0.1:11434/api/generate`) |

---

## 🚀 Installation

```bash
# Clone the repository
git clone https://github.com/abhishekgautam95/OpenForgeAI.git
cd OpenForgeAI

# (Optional) Create a virtual environment
python3 -m venv .venv
source .venv/bin/activate   # On Windows: .venv\Scripts\activate

# Ensure Ollama is running with your preferred model
ollama pull llama3.2
ollama serve
```

> **Note:** No external Python dependencies are required — OpenForgeAI uses only the Python standard library.

---

## ⚡ Quick Start

```bash
# Set your GitHub token
export GITHUB_TOKEN="ghp_your_personal_access_token"

# Run OpenForgeAI against a GitHub issue
python3 main.py \
  --repo owner/repo \
  --issue-id 42 \
  --ollama-model llama3.2
```

**Example output:**
```
[OpenForgeAI] Draft PR created: https://github.com/owner/repo/pull/43
```

---

## 🛠️ CLI Reference

```text
usage: main.py [-h] --repo REPO --issue-id ISSUE_ID
               [--github-token GITHUB_TOKEN] [--ollama-url OLLAMA_URL]
               [--ollama-model OLLAMA_MODEL] [--max-files MAX_FILES]
               [--workspace-root WORKSPACE_ROOT] [--keep-workspace]
```

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--repo` | ✅ | — | GitHub repo as `owner/name` or a full clone URL |
| `--issue-id` | ✅ | — | GitHub issue number to resolve |
| `--github-token` | ❌ | `$GITHUB_TOKEN` | GitHub PAT (falls back to the `GITHUB_TOKEN` env var) |
| `--ollama-url` | ❌ | `http://127.0.0.1:11434/api/generate` | Ollama API generate endpoint |
| `--ollama-model` | ❌ | `llama3.2` | Ollama model to use for code generation |
| `--max-files` | ❌ | `5` | Maximum number of files to include in the AI context |
| `--workspace-root` | ❌ | System temp dir | Custom root directory for temporary workspaces |
| `--keep-workspace` | ❌ | `false` | Retain the cloned workspace after execution (useful for debugging) |

---

## ⚙️ Configuration

### Environment Variables

| Variable | Description |
|----------|-------------|
| `GITHUB_TOKEN` | GitHub Personal Access Token with `repo` scope. Used when `--github-token` is not passed. |

### Ollama Setup

Make sure you have [Ollama](https://ollama.com/) installed and running:

```bash
# Pull the default model
ollama pull llama3.2

# Start the Ollama server (if not already running)
ollama serve
```

You can use any Ollama-compatible model by passing `--ollama-model <model-name>`.

---

## 🛡️ Safety & Guardrails

OpenForgeAI is designed with safety-first principles:

- **Isolated Workspaces** — Every run shallow-clones the repository into a unique temporary directory. Your local checkout is never modified.
- **Automatic Backups** — Before applying any patch, original files are backed up under `.openforgeai_backups/`.
- **Rollback on Failure** — If patch application fails, the tool automatically restores all files from backups.
- **Protected Branch Guard** — The PR bridge logic blocks direct pushes to protected branches.
- **Path Traversal Protection** — The workspace manager prevents any file access outside the cloned repository root.
- **Token Validation** — Placeholder tokens (e.g., `your_token`, `<token>`) are detected and rejected before any API call.
- **File Size Limits** — Files exceeding 100 KB are excluded from context extraction to prevent excessive memory usage.

---

## 📁 Project Structure

```
.
├── main.py                  # CLI entrypoint & orchestration
├── workspace_manager.py     # Workspace lifecycle & file-context extraction
├── src/
│   ├── __init__.py          # Package init
│   ├── bridge/
│   │   └── github_pr.py     # GitHub API integration for PRs
│   └── coder/
│       └── patcher.py       # AI diff generation & patch application
├── CHANGELOG.md             # Release history
├── CONTRIBUTING.md          # Contribution guidelines
├── VERSION                  # Current version (0.1.0)
├── .gitignore               # Git ignore rules
└── README.md                # This file
```

---

## 🤝 Contributing

Contributions are welcome! Please read our [Contributing Guide](CONTRIBUTING.md) before submitting a pull request.

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'feat: add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## 🗺️ Roadmap

- [ ] Add comprehensive test suite
- [ ] Add `pyproject.toml` for proper packaging & distribution
- [ ] Support for multiple LLM backends (OpenAI, Anthropic, etc.)
- [ ] Interactive mode for reviewing patches before PR creation
- [ ] Support for multi-file contextual diffs
- [ ] GitHub Actions integration for automated issue triage

---

## 📝 Changelog

See [CHANGELOG.md](CHANGELOG.md) for a detailed history of changes.

---

## 📄 License

No license file is currently included. A license (e.g., MIT) will be added before public distribution.

---

<div align="center">

**Built with ❤️ by [abhishekgautam95](https://github.com/abhishekgautam95)**

⭐ Star this repo if you find it useful!

</div>

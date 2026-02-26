# Contributing

## Workflow

1. Create a feature branch from `main`.
2. Keep changes focused and atomic.
3. Run local validation for the touched area.
4. Open a PR with clear summary and risk notes.

## Coding Standards

- Python code should remain type-aware and readable.
- Prefer explicit exceptions with actionable error messages.
- Keep safety checks in place for git/GitHub operations.

## Commit Messages

Use concise, intent-first messages, for example:

- `feat: add fallback candidate file scoring`
- `fix: improve GitHub token validation`
- `docs: update usage for ollama-url`

## Pull Requests

- Explain the problem and the chosen fix.
- Include test/verification steps performed.
- Call out any API behavior changes or user-visible effects.

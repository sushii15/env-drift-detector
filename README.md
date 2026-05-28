# env-drift-detector

![Python](https://img.shields.io/badge/python-3.8%2B-blue) ![License](https://img.shields.io/badge/license-MIT-green) ![Tests](https://img.shields.io/badge/tests-18%20passing-brightgreen) ![Zero deps](https://img.shields.io/badge/dependencies-zero-orange)

**Find the gap between your `.env.example` and what your code actually uses.**

env-drift-detector scans your codebase using Python AST and regex, extracts every environment variable reference (`os.getenv`, `os.environ.get`, `os.environ[key]`, `process.env.VAR`), and cross-references them against your `.env.example` file.

It catches two classes of bugs that are invisible to most teams:

- **Undocumented secrets** — env vars your code reads that aren't in `.env.example` (new developers silently fail, or you leak a credential that was never documented)
- **Dead config** — vars in `.env.example` that no code ever reads (configuration rot)

## Installation

```bash
# No install needed — zero dependencies, pure stdlib
git clone https://github.com/sushii15/env-drift-detector
cd env-drift-detector
python env_drift.py .
```

## Usage

```bash
# Scan current directory (auto-detects .env.example / .env.sample / .env.template)
python env_drift.py .

# Scan a specific project
python env_drift.py /path/to/my-app

# Point to a custom env file
python env_drift.py . --env-file .env.production.example

# Verbose: show file + line number for each finding
python env_drift.py . --verbose

# JSON output (pipe to jq, CI scripts, etc.)
python env_drift.py . --json | jq '.undocumented'

# Fail with exit code 1 if drift found — great for CI
python env_drift.py . --fail-on-drift
```

## Example Output

```
╔══════════════════════════════════════╗
║      env-drift-detector  report      ║
╚══════════════════════════════════════╝
  Root: /home/user/my-app
  Env example vars : 4
  Code-referenced  : 6

UNDOCUMENTED (2) — used in code but missing from .env.example:
    x STRIPE_WEBHOOK_SECRET
    x INTERNAL_API_TOKEN

DEAD CONFIG (1) — in .env.example but never used in code:
    ~ OLD_REDIS_URL

DOCUMENTED (4) — in both code and .env.example:

Drift score: 3 issue(s) found.
```

## What It Detects

| Pattern | Language |
|---|---|
| `os.getenv('VAR')` | Python |
| `os.environ.get('VAR')` | Python |
| `os.environ['VAR']` | Python |
| `process.env.VAR` | JS/TS |
| `process.env['VAR']` | JS/TS |

Scans `.py`, `.js`, `.ts`, `.jsx`, `.tsx`, `.mjs`, `.cjs` files. Automatically skips `node_modules`, `.git`, `__pycache__`, `venv`, `dist`, `build`.

## CI Integration

Add to your GitHub Actions workflow:

```yaml
- name: Check env drift
  run: python env_drift.py . --fail-on-drift
```

## Running Tests

```bash
python -m unittest test_env_drift -v
# 18 tests in ~0.04s
```

## Contributing

1. Fork the repo
2. Create a feature branch (`git checkout -b feature/my-feature`)
3. Add tests for any new behavior
4. Run the test suite (`python -m unittest test_env_drift -v`)
5. Open a pull request

## License

MIT License — see [LICENSE](LICENSE).

Copyright (c) 2026 sushii15

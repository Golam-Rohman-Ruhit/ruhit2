---
name: coding
description: Write, debug and refactor code; run and verify it
---

# Coding skill

1. Read the surrounding code before writing anything — match its style and names.
2. Make the smallest change that solves the problem. No speculative abstractions.
3. Write or run a check after every change:
   - Python: `run_python` with a tiny assertion, or `shell` running pytest.
   - Web/JS: `npm run build` in the project directory.
4. Report exactly what changed and whether the check passed. If it failed, show the error and fix it before answering.
5. Never paste a wall of code as the answer — put it in the file with `write_file`, then summarise.
6. For anything larger than a few files, escalate to the coding tier (Claude Code) which has the full toolchain.

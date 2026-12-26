# ReelBrain: project rules
- Specs live in PRD.md, DESIGN.md, ARCHITECTURE.md, TASKS.md, TESTING.md. Read the relevant sections before coding.
- Work one TASKS.md task at a time; tests required; tick boxes only when acceptance criteria pass.
- Python 3.11+, type hints, ruff. Timestamps stored in UTC.
- External services sit behind interfaces; tests use fakes. No network in default tests.
- Total cost must stay $0: no paid APIs as hard dependencies.
- Never log or commit secrets, media, or personal data (data/, .env, evals/private/ are gitignored).
- Keep docs in sync with code.
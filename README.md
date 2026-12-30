# Tarnfield submission preparation agent

Agents prepare every commercial property submission for an underwriter's decision. People decide and approve; every decision is recorded.

> Work in progress. Plan: `docs/BUILD_PLAN.md` · Scope: `docs/WORK_ORDER.md` · Client answers and assumptions: `docs/client-answers.md`

## Run locally
```bash
cp .env.example .env          # set MODEL_PROVIDER=ollama for free local runs
ollama pull qwen2.5:3b        # only if using Ollama
cd backend && uv sync && uv run pytest -q && uv run uvicorn app.main:app --reload
curl localhost:8000/health
```

## Model providers
| `MODEL_PROVIDER` | Use | Key |
|---|---|---|
| `ollama` | Local development and dev evals, free | none |
| `anthropic` | Live link and locked eval | `ANTHROPIC_API_KEY` in `.env` or the host's secret settings |

All model calls go through `backend/app/llm/gateway.py`: pinned model, JSON schema, one retry, cost logged.

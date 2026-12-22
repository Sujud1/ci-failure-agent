# ci-failure-agent

An AI agent that reads failing CI test results and logs, groups similar failures, and explains the likely root cause with a suggested fix.

> Work in progress — full documentation coming.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env   # then put your GEMINI_API_KEY in .env (never committed)
pytest
```

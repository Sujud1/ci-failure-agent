# ci-failure-agent

[![CI](https://github.com/Sujud1/ci-failure-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Sujud1/ci-failure-agent/actions/workflows/ci.yml)
[![coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Sujud1/ci-failure-agent/badges/coverage.json)](https://github.com/Sujud1/ci-failure-agent/actions/workflows/ci.yml)

An AI agent that reads failing CI test results and logs, groups similar failures, and explains the likely root cause with a suggested fix.

> Work in progress — full documentation coming.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env   # then put your GEMINI_API_KEY in .env (never committed)
pytest
```

## MCP server

```bash
pip install -e ".[mcp,gemini]"
claude mcp add ci-failure-agent -- cfa-mcp
```

Tools: `parse_ci_failures`, `cluster_ci_failures`, `analyze_ci_failures`.

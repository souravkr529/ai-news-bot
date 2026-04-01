# AI News Bot

This project generates scheduled AI newsletters and sends them by email.

## What It Runs

- Main AI newsletter
- Department newsletters for HR, Finance, and Sales

## Core Files

- `main.py`: runs the main newsletter flow
- `department_news_bot.py`: runs department newsletter flows
- `config.yaml`: content and prompt configuration
- `.env`: runtime secrets and recipient settings

## Local Run

```bash
python main.py
```

## Docker Run

```bash
docker compose up -d --build
```

## Required Setup

Configure these before running:

- LLM provider credentials
- SMTP credentials
- Recipient lists for main and department newsletters
- Schedule and timezone settings

## Output

Runtime artifacts are written to:

- `logs/`
- `output/`

## Notes

- Main and department newsletters maintain separate history tracking.
- Department newsletters run only when `RUN_DEPARTMENT_NEWS=true`.

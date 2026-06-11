# Storage Notes

`storage/database.py` is an async JSON storage layer for local project files.

It writes records under `Downloaded/.local_store/` by default:

- `assets.jsonl`
- `download_history.jsonl`
- `crawl_accounts.json`
- `crawl_runs.json`
- `transcript_jobs.jsonl`

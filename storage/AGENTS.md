# Storage Notes

`storage/database.py` is an async MySQL wrapper for the BZSJ manager database.

It creates and writes only `douyin_*` tables:

- `douyin_author`
- `douyin_aweme`
- `douyin_download_history`

Do not write Douyin download data into existing business tables such as
`ai_video_resource`.

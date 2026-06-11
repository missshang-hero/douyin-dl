import argparse
import json
from pathlib import Path

import requests

DEFAULT_SERVER = "http://your-server:8000"
COOKIE_PATH = Path(".cookies.json")


def main() -> None:
    parser = argparse.ArgumentParser(description="Push Douyin cookies to douyin-dl REST API.")
    parser.add_argument("--api", default=DEFAULT_SERVER, help="API base URL, e.g. http://server:8000")
    parser.add_argument("--cookie-file", default=str(COOKIE_PATH), help="Path to .cookies.json")
    args = parser.parse_args()

    cookies = json.loads(Path(args.cookie_file).read_text(encoding="utf-8"))
    resp = requests.post(
        f"{args.api.rstrip('/')}/api/v1/cookies",
        json={"cookies": cookies},
        timeout=30,
    )
    print(resp.status_code)
    print(resp.json())


if __name__ == "__main__":
    main()

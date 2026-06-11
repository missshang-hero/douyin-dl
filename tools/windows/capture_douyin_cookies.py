import asyncio
import json
from pathlib import Path

import yaml
from playwright.async_api import Error as PlaywrightError, async_playwright

PROFILE_DIR = Path("chrome-douyin-login")
CONFIG_PATH = Path("config.yml")
COOKIE_PATH = Path(".cookies.json")
CHROME_EXE = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
WAIT_SECONDS = 180
POLL_SECONDS = 3
REQUIRED_COOKIES = {"ttwid", "odin_tt", "passport_csrf_token"}


async def main() -> None:
    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            str(PROFILE_DIR.resolve()),
            headless=False,
            executable_path=CHROME_EXE,
        )
        page = context.pages[0] if context.pages else await context.new_page()
        await page.goto("https://www.douyin.com/", wait_until="domcontentloaded")
        print("请在打开的 Chrome 窗口里登录抖音。")
        print(f"我会自动检查 Cookie，最多等待 {WAIT_SECONDS} 秒；登录成功后不要关闭窗口。")
        cookies = []
        for elapsed in range(0, WAIT_SECONDS + 1, POLL_SECONDS):
            try:
                cookies = await context.cookies()
            except PlaywrightError as exc:
                raise RuntimeError(
                    "Chrome 窗口已关闭，无法读取 Cookie。请重新运行脚本，登录后不要关闭窗口。"
                ) from exc
            picked_names = {
                cookie["name"]
                for cookie in cookies
                if cookie.get("domain", "").endswith("douyin.com")
                or cookie.get("domain", "").endswith("iesdouyin.com")
            }
            if REQUIRED_COOKIES.issubset(picked_names):
                print("检测到关键 Cookie，开始写入。")
                break
            if elapsed and elapsed % 15 == 0:
                missing = sorted(REQUIRED_COOKIES - picked_names)
                print(f"等待登录中，仍缺少: {', '.join(missing)}")
            await asyncio.sleep(POLL_SECONDS)
        await context.close()

    picked = {
        cookie["name"]: cookie["value"]
        for cookie in cookies
        if cookie.get("domain", "").endswith("douyin.com")
        or cookie.get("domain", "").endswith("iesdouyin.com")
    }

    COOKIE_PATH.write_text(json.dumps(picked, ensure_ascii=False, indent=2), encoding="utf-8")

    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
    config["cookies"] = picked
    CONFIG_PATH.write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    missing = sorted(REQUIRED_COOKIES - picked.keys())
    print(f"已写入 {len(picked)} 个 Cookie 到 {CONFIG_PATH.resolve()}")
    if missing:
        print("仍缺少关键 Cookie: " + ", ".join(missing))
    else:
        print("关键 Cookie 已齐。")


if __name__ == "__main__":
    asyncio.run(main())

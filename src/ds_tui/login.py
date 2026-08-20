"""登录 chat.deepseek.com 并保存 session.json,供 TUI 复用登录态。

用法:`uv run ds-tui-login`(或 `python -m ds_tui.login`)
浏览器窗口打开后手动登录,回到终端按 Enter 完成保存。
"""

from playwright.sync_api import sync_playwright

from ds_tui.config import CHAT_URL, SESSION_PATH, USER_AGENT


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = browser.new_context(user_agent=USER_AGENT, locale="zh-CN")
        page = context.new_page()
        page.goto(CHAT_URL)

        input("登录完成后按 Enter")

        SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
        context.storage_state(path=str(SESSION_PATH))
        print(f"已保存登录态到 {SESSION_PATH}")
        browser.close()


if __name__ == "__main__":
    main()

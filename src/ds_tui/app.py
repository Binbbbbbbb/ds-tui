"""Textual 界面:RichLog 对话区 + 流式回答面板 + Input 输入框。"""

from __future__ import annotations

import sys

from rich.markdown import Markdown
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.widgets import Footer, Header, Input, RichLog, Static
from textual.widgets import Markdown as MarkdownView

from .client import DeepSeekClient
from .config import SESSION_PATH


class DeepSeekApp(App):
    """DeepSeek 终端客户端主界面。"""

    TITLE = "DeepSeek TUI"

    CSS = """
    /* 深色主题:#181818 背景 */
    $background: #181818;
    $surface: #181818;
    $panel: #181818;

    Screen {
        background: #181818;
    }

    Footer {
        background: #181818;
    }

    #log {
        height: 1fr;
        padding: 0 1;
        border-bottom: solid $primary;
    }

    /* 流式回答面板:回答生成期间显示,完成后隐藏 */
    #stream {
        height: 30%;
        padding: 0 1;
        display: none;
        border-top: dashed $primary;
    }

    #status {
        height: 1;
        padding: 0 1;
        color: $text-muted;
    }

    #input {
        border: none;
    }
    """

    def __init__(self, headless: bool = True) -> None:
        super().__init__()
        self._headless = headless
        self._client = DeepSeekClient(SESSION_PATH, headless=headless)
        self._busy = False

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield RichLog(id="log", markup=True, highlight=True, wrap=True)
        yield MarkdownView(id="stream")
        yield Static("正在启动浏览器…", id="status")
        yield Input(placeholder="向 DeepSeek 提问,回车发送", id="input")
        yield Footer()

    def on_mount(self) -> None:
        self._log = self.query_one("#log", RichLog)
        self._stream = self.query_one("#stream", MarkdownView)
        self._status = self.query_one("#status", Static)
        self._input = self.query_one("#input", Input)
        self._log.write(
            Text("欢迎使用 DeepSeek TUI。输入问题后回车发送。", style="italic dim")
        )
        self._input.focus()
        self._warmup()

    @work(thread=True)
    def _warmup(self) -> None:
        """后台预热浏览器,让首次提问无需等待启动时间。"""
        try:
            self._client.ensure_started()
            if not self._busy:
                self.call_from_thread(self._status.update, "就绪")
        except Exception:
            pass  # 预热失败不打扰用户,首次提问时会重试并显示错误

    @on(Input.Submitted)
    def _on_submit(self, event: Input.Submitted) -> None:
        if self._busy:
            self._status.update("请等待当前回答完成…")
            return

        question = event.value.strip()
        if not question:
            return

        event.input.value = ""
        self._busy = True
        self._input.disabled = True

        self._log.write(Text("\n你:", style="bold cyan"))
        self._log.write(Text(question))
        self._status.update("DeepSeek 正在思考…")
        self._ask(question)

    @work(thread=True)
    def _ask(self, question: str) -> None:
        """在后台线程里阻塞等待回答;浏览器操作由客户端内部串行调度。"""
        try:
            answer = self._client.ask(question, on_progress=self._on_progress)
        except Exception as exc:  # noqa: BLE001 - 任何错误都回显给用户
            self.call_from_thread(self._on_done, None, exc)
        else:
            self.call_from_thread(self._on_done, answer, None)

    def _on_progress(self, text: str) -> None:
        """流式回答的进度回调(在客户端浏览器线程里调用)。"""
        self.call_from_thread(self._render_stream, text)

    def _render_stream(self, text: str) -> None:
        """在主线程更新流式回答面板。"""
        self._stream.update(text)
        self._stream.display = True
        self._stream.scroll_end(animate=False)
        self._status.update(f"DeepSeek 正在回答…({len(text)} 字)")

    def _on_done(self, answer: str | None, exc: Exception | None) -> None:
        """回到主线程更新界面。"""
        self._stream.display = False
        self._log.write(Text("\nDeepSeek:", style="bold green"))
        if exc is not None:
            self._log.write(Text(f"请求失败:{exc}", style="bold red"))
            self._status.update(
                "出错了。若登录已过期,请重新运行 `uv run ds-tui-login` 登录"
            )
        else:
            self._log.write(Markdown(answer))
            self._status.update("就绪")

        self._busy = False
        self._input.disabled = False
        self._input.focus()

    def on_unmount(self) -> None:
        """退出时请求关闭浏览器(由客户端内部线程异步清理,不阻塞界面)。"""
        self._client.close()


def main() -> None:
    """命令行入口:`ds-tui` / `python -m ds_tui`(加 `--headed` 显示浏览器窗口)。"""
    DeepSeekApp(headless="--headed" not in sys.argv).run()

"""Textual 界面:对话区(回答直接流式生成)+ Input 输入框。"""

from __future__ import annotations

import sys
import threading
import time

from rich.markdown import Markdown
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Footer, Header, Input, Static

from .client import DeepSeekClient
from .config import SESSION_PATH

# 回答文本停更这么久后提前解锁输入框(客户端会在后台继续确认完整性)
UNLOCK_DELAY = 1.5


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

    /* 对话区里的每条消息(用户提问、助手回答) */
    #log Static {
        width: 1fr;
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
        self._answer_widget: Static | None = None  # 正在生成的回答组件
        self._turn = 0  # 提问轮次:迟到的旧轮回调按此过滤
        self._last_progress_at: float | None = None  # 最近一次流式更新的时间
        self._cancel_event = threading.Event()  # 新一轮提问时取消上一轮的确认

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)
        yield VerticalScroll(id="log")
        yield Static("正在启动浏览器…", id="status")
        yield Input(placeholder="向 DeepSeek 提问,回车发送", id="input")
        yield Footer()

    def on_mount(self) -> None:
        self._history = self.query_one("#log", VerticalScroll)
        self._status = self.query_one("#status", Static)
        self._input = self.query_one("#input", Input)
        self._mount_message(
            Text("欢迎使用 DeepSeek TUI。输入问题后回车发送。", style="italic dim")
        )
        self._input.focus()
        self.set_interval(0.5, self._maybe_unlock_input)
        self._warmup()

    # -- 消息渲染 ---------------------------------------------------------

    def _mount_message(self, content: Text | Markdown) -> None:
        """在对话区末尾追加一条消息,并滚动到底部。"""
        self._history.mount(Static(content))
        self._history.call_after_refresh(self._history.scroll_end, animate=False)

    # -- 浏览器 -----------------------------------------------------------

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
        question = event.value.strip()
        if not question:
            return

        cancel_event = threading.Event()
        self._cancel_event.set()  # 取消上一轮还在确认的回答
        self._cancel_event = cancel_event
        turn = self._turn = self._turn + 1

        event.input.value = ""
        self._busy = True
        self._input.disabled = True
        self._last_progress_at = None
        self._answer_widget = None

        self._mount_message(Text.assemble(("你:", "bold cyan"), f"\n{question}"))
        self._status.update("DeepSeek 正在思考…")
        self._ask(question, turn, cancel_event)

    @work(thread=True)
    def _ask(self, question: str, turn: int, cancel_event: threading.Event) -> None:
        """在后台线程里阻塞等待回答;浏览器操作由客户端内部串行调度。"""

        def on_progress(text: str) -> None:
            self.call_from_thread(self._render_stream, text, turn)

        try:
            answer = self._client.ask(
                question, on_progress=on_progress, cancel_event=cancel_event
            )
        except Exception as exc:  # noqa: BLE001 - 任何错误都回显给用户
            self.call_from_thread(self._on_done, None, exc, turn)
        else:
            self.call_from_thread(self._on_done, answer, None, turn)

    def _render_stream(self, text: str, turn: int) -> None:
        """在主线程把正在生成的回答实时更新到对话区(原地增长,不搬家)。"""
        if turn != self._turn:
            return  # 上一轮回答的迟到进度,忽略
        self._last_progress_at = time.monotonic()
        if self._answer_widget is None:
            self._mount_message(Text("DeepSeek:", style="bold green"))
            self._answer_widget = Static(Markdown(text))
            self._history.mount(self._answer_widget)
        else:
            self._answer_widget.update(Markdown(text))
        self._history.call_after_refresh(self._history.scroll_end, animate=False)
        self._status.update(f"DeepSeek 正在回答…({len(text)} 字)")

    def _maybe_unlock_input(self) -> None:
        """回答文本停更一段时间后提前解锁输入框,无需等待客户端最终确认。"""
        if (
            self._input.disabled
            and self._last_progress_at is not None
            and time.monotonic() - self._last_progress_at >= UNLOCK_DELAY
        ):
            self._input.disabled = False
            self._status.update("就绪")
            self._input.focus()

    def _on_done(self, answer: str | None, exc: Exception | None, turn: int) -> None:
        """回到主线程更新界面。"""
        if turn != self._turn:
            return  # 已有新一轮提问,这一轮的结果已在流式阶段展示完毕

        if self._answer_widget is not None:
            # 收尾:把正在生成的内容替换为最终答案或错误提示
            if exc is not None:
                self._answer_widget.update(Text(f"请求失败:{exc}", style="bold red"))
            elif answer:
                self._answer_widget.update(Markdown(answer))
        else:
            self._mount_message(Text("DeepSeek:", style="bold green"))
            if exc is not None:
                self._mount_message(Text(f"请求失败:{exc}", style="bold red"))
            elif answer:
                self._mount_message(Markdown(answer))

        self._answer_widget = None
        if exc is not None:
            self._status.update(
                "出错了。若登录已过期,请重新运行 `uv run ds-tui-login` 登录"
            )
        else:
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

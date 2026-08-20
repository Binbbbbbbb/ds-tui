"""chat.deepseek.com 的 Playwright 客户端封装。

要点:
- Playwright 的 sync API 绑定创建它的线程,因此所有浏览器操作都在客户端
  自有的单个后台线程里串行执行;对外接口可从任意线程调用。
- 发送消息后轮询页面上的助手回答块,直到文本连续若干轮不再变化,
  判定流式输出结束。
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from playwright.sync_api import Browser, BrowserContext, Error as PlaywrightError
from playwright.sync_api import Page, Playwright, sync_playwright

from .config import (
    ASSISTANT_SELECTORS,
    CHAT_URL,
    INPUT_SELECTORS,
    INPUT_TIMEOUT_MS,
    POLL_INTERVAL_MS,
    STABLE_ROUNDS,
    USER_AGENT,
)

ANSWER_TIMEOUT = 120.0  # 思考 + 流式输出的最长等待(秒)

T = TypeVar("T")


class DeepSeekClient:
    """封装 Playwright 对 chat.deepseek.com 的操作。"""

    def __init__(self, session_path: Path, headless: bool = True) -> None:
        self.session_path = session_path
        self.headless = headless
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._input_selector = ""
        self._ready = False
        self._closed = False
        self._stop_requested = False
        self._start_lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue()
        self._thread = threading.Thread(
            target=self._loop, name="deepseek-browser", daemon=True
        )
        self._thread.start()

    # -- 线程调度 ---------------------------------------------------------

    def _loop(self) -> None:
        """浏览器专属线程:串行执行所有阻塞操作,收到 None 时退出。"""
        while True:
            job = self._queue.get()
            if job is None:  # 关闭信号
                return
            fn, args, result_queue = job
            try:
                result = fn(*args)
                outcome = "ok"
            except Exception as exc:  # noqa: BLE001 - 转交到调用线程抛出
                result, outcome = exc, "error"
            if result_queue is not None:
                result_queue.put((outcome, result))

    def _run(self, fn: Callable[..., T], *args: object) -> T:
        """把调用交给浏览器专属线程执行,并同步等待结果。"""
        if self._closed:
            raise RuntimeError("客户端已关闭")
        result_queue: queue.Queue = queue.Queue()
        self._queue.put((fn, args, result_queue))
        outcome, value = result_queue.get()
        if outcome == "error" and isinstance(value, BaseException):
            raise value
        return value

    # -- 生命周期 ---------------------------------------------------------

    def ensure_started(self) -> None:
        """确保浏览器已启动并停在聊天页(首次调用时真正启动,并发安全)。"""
        if self._ready:
            return
        with self._start_lock:
            if self._ready:
                return
            self._run(self.start)
            self._ready = True

    def start(self) -> None:
        """在专属线程内启动浏览器、恢复登录态并等待输入框就绪。"""
        pw = sync_playwright().start()
        browser = pw.chromium.launch(
            headless=self.headless,
            args=["--disable-blink-features=AutomationControlled"],
        )

        try:
            context_kwargs: dict = {
                "user_agent": USER_AGENT,
                "viewport": {"width": 1440, "height": 900},
                "locale": "zh-CN",
            }
            if self.session_path.exists():
                # storage_state 会同时恢复 cookie 和 localStorage(含登录态)
                context_kwargs["storage_state"] = str(self.session_path)

            context = browser.new_context(**context_kwargs)
            page = context.new_page()
            page.goto(CHAT_URL, wait_until="domcontentloaded", timeout=60_000)

            self._pw = pw
            self._browser = browser
            self._context = context
            self._page = page
            self._wait_for_input()
        except Exception:
            # 启动失败时清理本次资源,允许下次重试
            for closer in (browser.close, pw.stop):
                try:
                    closer()
                except Exception:  # noqa: BLE001
                    pass
            raise

    def close(self) -> None:
        """请求停止并清理浏览器;可从任意线程调用,不会阻塞。"""
        if self._closed:
            return
        self._closed = True
        self._stop_requested = True  # 让进行中的 ask 尽快返回
        self._queue.put((self._close_browser, (), None))
        self._queue.put(None)  # 清理完成后 worker 退出

    def _close_browser(self) -> None:
        """尽力清理 Playwright 资源,失败不影响退出。"""
        for closer in (
            lambda: self._context and self._context.close(),
            lambda: self._browser and self._browser.close(),
            lambda: self._pw and self._pw.stop(),
        ):
            try:
                closer()
            except Exception:  # noqa: BLE001
                pass

    # -- 页面元素 ---------------------------------------------------------

    def _wait_for_input(self) -> None:
        """按候选选择器依次等待输入框;全部超时说明未登录或页面改版。"""
        assert self._page is not None, "先调用 start() 再等待输入框"
        per_selector = INPUT_TIMEOUT_MS / len(INPUT_SELECTORS)
        for selector in INPUT_SELECTORS:
            try:
                self._page.wait_for_selector(selector, timeout=per_selector)
                self._input_selector = selector
                return
            except PlaywrightError:
                continue
        raise RuntimeError(
            "页面未出现输入框:可能未登录、登录已过期,或页面改版导致选择器失效。"
            "请重新运行 `uv run ds-tui-login` 登录后再试。"
        )

    def _assistant_texts(self) -> list[str]:
        """返回页面上所有助手回答块的文本(按出现顺序)。"""
        assert self._page is not None, "先调用 start() 再读取回答"
        for selector in ASSISTANT_SELECTORS:
            try:
                blocks = self._page.eval_on_selector_all(
                    selector, "els => els.map(e => e.innerText)"
                )
            except PlaywrightError:
                continue
            if blocks:
                return blocks
        return []

    # -- 提问 -------------------------------------------------------------

    def ask(
        self,
        question: str,
        timeout: float = ANSWER_TIMEOUT,
        on_progress: Callable[[str], None] | None = None,
    ) -> str:
        """发送问题,阻塞等待完整回答并返回纯文本。

        on_progress 在回答文本增长时被调用(位于浏览器线程内),用于流式展示。
        """
        self.ensure_started()
        return self._run(self._ask_impl, question, timeout, on_progress)

    def _ask_impl(
        self,
        question: str,
        timeout: float,
        on_progress: Callable[[str], None] | None,
    ) -> str:
        assert self._page is not None, "先调用 start() 再 ask()"
        # 记录发送前的回答数,只收集本轮新增的回答,
        # 避免把上一轮的旧回答误判为本轮结果
        start_index = len(self._assistant_texts())
        self._page.fill(self._input_selector, question)
        self._page.press(self._input_selector, "Enter")
        return self._collect_answer(question, start_index, timeout, on_progress)

    def _collect_answer(
        self,
        question: str,
        start_index: int,
        timeout: float,
        on_progress: Callable[[str], None] | None,
    ) -> str:
        """轮询本轮新增的助手块,直到文本连续若干轮不再变化(流式结束)。"""
        assert self._page is not None, "先调用 start() 再收集回答"
        deadline = time.monotonic() + timeout
        last_text = ""
        stable_rounds = 0

        while time.monotonic() < deadline:
            if self._stop_requested:
                return last_text
            blocks = self._assistant_texts()[start_index:]
            # 过滤空块,以及兜底选择器下用户消息的回声
            fresh = [b.strip() for b in blocks if b.strip() and b.strip() != question]
            current = fresh[-1] if fresh else ""

            if current:
                if current == last_text:
                    stable_rounds += 1
                    if stable_rounds >= STABLE_ROUNDS:
                        return current
                else:
                    stable_rounds = 0
                    if on_progress is not None:
                        on_progress(current)
                last_text = current

            self._page.wait_for_timeout(POLL_INTERVAL_MS)

        if last_text:
            return last_text  # 超时前已有部分内容,先返回
        return "（超时:未收到回答,请检查网络,或重新运行 `uv run ds-tui-login` 登录）"

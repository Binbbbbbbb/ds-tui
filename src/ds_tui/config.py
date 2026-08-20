"""共享配置:路径与 DeepSeek 网页版的选择器适配(页面改版时优先看这里)。"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CHAT_URL = "https://chat.deepseek.com"


def _session_path() -> Path:
    """登录态文件位置:优先 $DS_TUI_SESSION,否则 XDG 配置目录。"""
    override = os.environ.get("DS_TUI_SESSION")
    if override:
        return Path(override).expanduser()
    config_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(config_home) if config_home else Path.home() / ".config"
    return base / "ds-tui" / "session.json"


SESSION_PATH = _session_path()

# 兼容旧版本:项目根目录的登录态自动迁移到新位置(只迁移一次)
_LEGACY_SESSION_PATH = PROJECT_ROOT / "session.json"
if not SESSION_PATH.exists() and _LEGACY_SESSION_PATH.exists():
    SESSION_PATH.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(_LEGACY_SESSION_PATH, SESSION_PATH)

# 输入框候选选择器(新版 → 旧版 → 兜底),按顺序逐个尝试
INPUT_SELECTORS = [
    "textarea[placeholder*='发送消息']",
    "textarea#chat-input",
    "textarea",
]

# 助手回答块:新版页面带 ds-assistant-message-main-content 类,用于和用户
# 消息区分;旧版页面退化为匹配所有 markdown 容器
ASSISTANT_SELECTORS = [
    ".ds-markdown.ds-assistant-message-main-content",
    ".ds-markdown",
]

# 无头模式下默认 UA 会带 HeadlessChrome 字样,容易被识别,这里用普通 Chrome UA
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 等待输入框出现的总超时(毫秒),会平均分配给每个候选选择器
INPUT_TIMEOUT_MS = 30_000

# 思考过程容器:深度思考模式下嵌在助手消息里(如 ds-think-content),
# 提取回答文本时剔除
THINK_SELECTOR = "[class*='ds-think']"

# 回答收集的轮询间隔(毫秒)
POLL_INTERVAL_MS = 200

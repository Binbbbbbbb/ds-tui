# DeepSeek TUI

基于 Textual + Playwright 的 chat.deepseek.com 终端客户端。

## 安装

需要 Python >= 3.14,推荐用 uv 管理。

### 全局命令(推荐日常使用)

```bash
uv tool install .                 # 安装 ds-tui / ds-tui-login 到 ~/.local/bin
uv run playwright install chromium
```

之后在任意目录直接调用:

```bash
ds-tui                            # 启动 TUI
ds-tui --headed                   # 显示浏览器窗口,便于调试
ds-tui-login                      # 登录并保存登录态
```

更新代码后重新执行 `uv tool install . --force`。

### 开发模式

```bash
uv sync                           # 装依赖,并把本包以 editable 方式装进 venv
uv run ds-tui                     # 或:python -m ds_tui
uv run ds-tui-login
```

登录态保存在 `~/.config/ds-tui/session.json`(可用环境变量 `DS_TUI_SESSION`
覆盖;旧版本项目根目录下的 session.json 会在首次运行时自动迁移)。

## 在新电脑上安装

1. 把代码带到新电脑(二选一):

   ```bash
   # 方式 A:git(推荐,需要先把项目推到 GitHub 等远程)
   git clone <你的仓库地址> ds_tui && cd ds_tui

   # 方式 B:直接拷贝项目目录(scp / rsync / U盘,含隐藏文件)
   ```

2. 安装 uv(Python 3.14 会由 uv 自动下载,无需手动安装):

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

3. 安装全局命令并下载浏览器:

   ```bash
   uv tool install .
   uv run playwright install chromium
   ```

4. 登录一次(会打开浏览器,登录 DeepSeek 账号后回到终端按 Enter):

   ```bash
   ds-tui-login
   ```

5. 完成,直接 `ds-tui` 即可使用。

登录态不必从旧电脑拷贝,每台机器重新登录一次即可;若确实想拷贝,
把旧电脑的 session.json 放到新电脑 `~/.config/ds-tui/session.json`
也可以(但 cookie 可能绑定设备,重新登录更可靠)。

## 结构

```
src/ds_tui/
├── __init__.py
├── __main__.py   # python -m ds_tui 入口
├── app.py        # Textual 界面 + 命令行入口
├── client.py     # Playwright 封装(浏览器会话、发送、回答收集)
├── config.py     # 路径与页面选择器(页面改版导致失效时优先看这里)
└── login.py      # 登录并保存登录态(ds-tui-login)
```

## 常见问题

- **提示"页面未出现输入框"**:登录已过期或页面改版。先重新运行
  `uv run ds-tui-login`;若仍失败,检查 `src/ds_tui/config.py` 中的选择器。
- **长时间无输出**:回答收集最长等待 120 秒,超时会在界面显示提示信息。

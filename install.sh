#!/usr/bin/env bash
set -euo pipefail
dir="$(cd "$(dirname "$0")" && pwd)"
base="${BANGXUE_HOME:-$HOME/.bangxue}"
bin="${BANGXUE_BIN_DIR:-$HOME/.local/bin}"
python="${PYTHON:-python3}"
extra=playwright
force_chromium=0
usage() { echo "用法：bash install.sh [--mcp] [--download-chromium]" >&2; }
while [ $# -gt 0 ]; do
  case "$1" in
    --mcp) extra=playwright,mcp ;;
    --download-chromium) force_chromium=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 2 ;;
  esac
  shift
done
if ! command -v "$python" >/dev/null; then
  echo "源码安装需要 Python 3.9+，也可以使用已打包的控制面板。" >&2
  exit 1
fi
find_system_chrome() {
  local candidates=(
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    "$HOME/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  )
  local c name found
  for c in "${candidates[@]}"; do
    if [ -f "$c" ]; then printf '%s\n' "$c"; return 0; fi
  done
  for name in google-chrome google-chrome-stable; do
    if command -v "$name" >/dev/null 2>&1; then
      found="$(command -v "$name")"
      if [ -f "$found" ]; then printf '%s\n' "$found"; return 0; fi
    fi
  done
  return 1
}
mkdir -p "$base" "$bin"
venv="$base/venv"
if [ ! -x "$venv/bin/python" ]; then "$python" -m venv "$venv"; fi
"$venv/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else "请使用 Python 3.9 或更高版本")'
if [[ "$extra" == *,mcp ]]; then
  "$venv/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else "MCP 需要 Python 3.10+，请使用新版 Python 与新的 BANGXUE_HOME")'
fi
echo "正在安装本版本及浏览器组件…"
# Build from this checkout, so a historical dist wheel cannot override edits.
"$venv/bin/python" -m pip install "$dir[$extra]"
chrome_bin=""
if [ "$force_chromium" -eq 1 ]; then
  echo "按 --download-chromium 指定，安装 Playwright Chromium…"
  "$venv/bin/python" -m playwright install chromium
elif chrome_bin="$(find_system_chrome)"; then
  echo "检测到系统 Google Chrome（$chrome_bin），跳过 Playwright Chromium 下载；如需独立 Chromium 可传 --download-chromium。"
else
  chrome_bin=""
  echo "未检测到系统 Google Chrome，安装 Playwright Chromium…"
  "$venv/bin/python" -m playwright install chromium
fi
check_dir="$(mktemp -d "${TMPDIR:-/tmp}/bangxue-check.XXXXXX")"
trap 'rm -rf "$check_dir"' EXIT
BANGXUE_CHECK_DIR="$check_dir" BANGXUE_CHECK_CHROME="$chrome_bin" "$venv/bin/python" -c 'import os; from bangxue.drivers.playwright_driver import PlaywrightDriver; assert PlaywrightDriver(profile_dir=os.environ["BANGXUE_CHECK_DIR"], executable_path=os.environ.get("BANGXUE_CHECK_CHROME") or None).available(), "浏览器组件尚未就绪"'
rm -rf "$check_dir"
trap - EXIT
ln -sf "$venv/bin/bangxue" "$bin/bangxue"
if [[ "$extra" == *,mcp ]]; then
  "$venv/bin/python" -c 'from mcp.server.fastmcp import FastMCP'
  ln -sf "$venv/bin/bangxue-mcp" "$bin/bangxue-mcp"
  echo "MCP 命令入口：$bin/bangxue-mcp"
fi
echo "安装完成。打开控制面板：\"$bin/bangxue\" panel"
path_entry="${bin%/}"
case ":${PATH}:" in
  *":${path_entry}:"*) in_path=1 ;;
  *) in_path=0 ;;
esac
if [ "$in_path" -eq 0 ]; then
  echo ""
  echo "提示：$bin 当前不在 PATH 环境变量中。"
  echo "当前终端立即生效的一行命令（也可追加到 ~/.zshrc 或 ~/.bashrc）："
  printf "  export PATH=\"%s:\$PATH\"\n" "$bin"
  echo "添加后请重启终端（关闭并重新打开终端窗口），之后可直接运行 bangxue。"
fi

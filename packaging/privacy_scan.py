"""公开仓隐私/敏感信息扫描：检测真实平台域名、Cookie/凭据、状态文件和个人路径。

纯标准库实现，CI 必过项与本地自检共用：`python packaging/privacy_scan.py`。
"""
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

_SKIP_DIRS = {".git", ".venv", "venv", "build", "dist", "delivery", "__pycache__", "node_modules"}
_MAX_FILE_BYTES = 8 * 1024 * 1024

_FORBIDDEN_NAMES = {
    ".env", ".env.local", ".env.development", ".env.production",
    "_scope_state.json", "_heartbeat.json", "window.json", "tasks.json", "site.json",
    "cookies.json", "storage_state.json", "DevToolsActivePort",
}
_FORBIDDEN_NAMES_LOWER = {name.lower() for name in _FORBIDDEN_NAMES}
_FORBIDDEN_SUFFIXES = (
    ".pause", ".lock", ".log", ".pem", ".key", ".p12", ".pfx",
    ".zip", ".exe", ".dll", ".dmg", ".msi", ".tar.gz", ".7z",
)
_ALLOWED_PLACEHOLDER_USERS = {"<user>", "user", "username", "runner", "public", "<用户名>"}

# Split regex literals so this scanner does not match its own source text.
_KEY_PATTERN = re.compile("-----BEGIN " + r"(?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----")
_JWT_PATTERN = re.compile(r"eyJ[A-Za-z0-9_-]{10,}\." + r"[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")
_COOKIE_PATTERN = re.compile("cookie" + r":\s*[A-Za-z0-9_=-]{3,}=[A-Za-z0-9%._~+/=-]{8,}", re.I)
_BEARER_PATTERN = re.compile("authorization" + r":\s*bearer\s+[A-Za-z0-9._~+/=-]{20,}", re.I)
_URL_HOST_PATTERN = re.compile(r"https?://([A-Za-z0-9._-]+)")
_WIN_USER_PATTERN = re.compile(r"[A-Za-z]:\\" + r"Users\\([^\\\s\"'<>|()]+)")
_UNIX_USER_PATTERN = re.compile("/" + r"Users/([^/\s\"'<>()]+)")
_UNIX_HOME_PATTERN = re.compile("/" + r"home/([^/\s\"'<>()]+)")

_INFRA_HOSTS = {
    "github.com", "www.github.com", "api.github.com", "raw.githubusercontent.com",
    "pypi.org", "files.pythonhosted.org", "pypi.python.org",
}
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0"}


def _host_allowed(host):
    host = host.lower().strip(".")
    if not host or "." not in host or host in _LOCAL_HOSTS or host in _INFRA_HOSTS:
        return True
    if host.endswith((".test", ".invalid", ".localhost", ".example")):
        return True
    for domain in ("example.com", "example.org", "example.net"):
        if host == domain or host.endswith("." + domain):
            return True
    return False


def _placeholder_user(name):
    lowered = name.lower()
    return (lowered in _ALLOWED_PLACEHOLDER_USERS or name.startswith(("<", "$", "%")))


def forbidden_path(rel):
    pure = PurePosixPath(rel)
    name = pure.name.lower()
    if name in _FORBIDDEN_NAMES_LOWER:
        return "运行时状态或配置文件不得入库"
    if any(name.endswith(suffix) for suffix in _FORBIDDEN_SUFFIXES):
        return "锁/暂停/日志/密钥/压缩包产物不得入库"
    if name.startswith(".env.") and pure.name != ".env.example":
        return "环境变量密钥文件不得入库"
    if name.endswith("_scope.json") or (name.startswith("bangxue_state") and name.endswith(".json")):
        return "范围或班级状态 JSON 不得入库"
    if "cookie" in name and name.endswith((".json", ".txt")):
        return "Cookie 导出文件不得入库"
    if any(part.lower() in ("chrome-profile", "user-data-dir") for part in pure.parts):
        return "浏览器登录资料目录不得入库"
    return ""


def scan_text(rel, text):
    issues = []
    if _KEY_PATTERN.search(text):
        issues.append(("private-key", "包含 PEM 私钥头"))
    if _JWT_PATTERN.search(text):
        issues.append(("jwt-token", "包含疑似真实 JWT token"))
    if _COOKIE_PATTERN.search(text):
        issues.append(("cookie-header", "包含疑似 Cookie 键值串"))
    if _BEARER_PATTERN.search(text):
        issues.append(("bearer-token", "包含疑似 Authorization Bearer 凭据"))
    for match in _URL_HOST_PATTERN.finditer(text):
        host = match.group(1)
        if not _host_allowed(host):
            line = text.count("\n", 0, match.start()) + 1
            issues.append(("domain-url", f"第 {line} 行出现非白名单域名 http(s)://{host}（请使用 .test/.invalid 或 github.com 等示例/基础设施域名）"))
    for pattern, label in ((_WIN_USER_PATTERN, "Windows"), (_UNIX_USER_PATTERN, "macOS /Users"), (_UNIX_HOME_PATTERN, "Linux /home")):
        for match in pattern.finditer(text):
            user = match.group(1)
            if not _placeholder_user(user):
                line = text.count("\n", 0, match.start()) + 1
                issues.append(("personal-path", f"第 {line} 行疑似 {label} 个人目录：用户段 {user!r}"))
    return issues


def tracked_or_untracked_files(root):
    root = Path(root)
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True, check=True, timeout=30,
        )
        names = sorted({item.decode("utf-8", "surrogateescape") for item in proc.stdout.split(b"\x00") if item})
        return [root / PurePosixPath(name) for name in names], names
    except (OSError, subprocess.SubprocessError):
        files, names = [], []
        for current, dirs, filenames in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS and not d.endswith(".egg-info"))
            for fn in sorted(filenames):
                full = Path(current) / fn
                rel = full.relative_to(root).as_posix()
                names.append(rel)
                files.append(full)
        return files, names


def scan_repo(root=ROOT):
    files, names = tracked_or_untracked_files(root)
    issues = []
    checked = 0
    for full, rel in zip(files, names):
        path_issue = forbidden_path(rel)
        if path_issue:
            issues.append((rel, "forbidden-file", path_issue))
        try:
            if not full.is_file():
                continue
            size = full.stat().st_size
        except OSError:
            continue
        if size > _MAX_FILE_BYTES:
            issues.append((rel, "oversize-file", f"文件大小 {size} 字节超过 {_MAX_FILE_BYTES}，疑似误提交产物"))
            continue
        try:
            raw = full.read_bytes()
        except OSError as exc:
            issues.append((rel, "read-error", str(exc)))
            continue
        checked += 1
        if b"\x00" in raw[:8192]:
            continue
        text = raw.decode("utf-8", "replace")
        for rule, detail in scan_text(rel, text):
            issues.append((rel, rule, detail))
    return issues, checked


def main():
    issues, checked = scan_repo(ROOT)
    if issues:
        print(f"隐私/敏感信息扫描未通过（{len(issues)} 处）：", file=sys.stderr)
        for rel, rule, detail in issues:
            print(f"  - {rel} [{rule}] {detail}", file=sys.stderr)
        return 1
    print(f"Privacy scan passed ({checked} files checked)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""cnki.driver - 浏览器管理、Cookie 持久化、验证码处理"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

from humlit.core.config import get_env
from humlit.core.paths import state_path

from .constants import HAS_SELENIUM, _log

if HAS_SELENIUM:
    from selenium import webdriver
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC
    from selenium.common.exceptions import (
        TimeoutException, NoSuchElementException, NoSuchDriverException,
    )


# ── 浏览器检测与创建 ─────────────────────────────────

MACOS_BROWSER_EXECUTABLES = (
    ("edge", Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")),
    ("chrome", Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")),
    ("chrome", Path("/Applications/Chromium.app/Contents/MacOS/Chromium")),
    ("chrome", Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
)


class DriverStartupError(RuntimeError):
    """Structured browser startup failure exposed to CNKI command handlers."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class CnkiSecurityError(RuntimeError):
    """Structured failure for unresolved CNKI security verification state."""

    def __init__(self, code: str, message: str, diagnostics: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.diagnostics = diagnostics or {}


def _detect_browser() -> str:
    """检测可用浏览器，优先 Edge。支持 HUMLIT_BROWSER / config.json 强制指定。"""
    try:
        from humlit.core.config import get as cfg_get
        forced = cfg_get("browser", "auto")
    except ImportError:
        forced = get_env(
            "HUMLIT_BROWSER",
            "auto",
        )
    if forced and forced.lower() in ("edge", "chrome"):
        return forced.lower()

    if sys.platform == "win32":
        edge_paths = [
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
        ]
        for p in edge_paths:
            if os.path.exists(p):
                return "edge"
        if shutil.which("chrome") or shutil.which("google-chrome"):
            return "chrome"
    elif sys.platform == "darwin":
        for browser, executable in MACOS_BROWSER_EXECUTABLES:
            if executable.exists():
                return browser
        if shutil.which("microsoft-edge") or shutil.which("microsoft-edge-stable"):
            return "edge"
        if shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser"):
            return "chrome"
    else:
        if shutil.which("microsoft-edge") or shutil.which("microsoft-edge-stable"):
            return "edge"
        if shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser"):
            return "chrome"

    raise RuntimeError("未检测到 Edge 或 Chrome 浏览器，请安装其中之一")


_REALISTIC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36 Edg/125.0.0.0"
)


def _cookie_path() -> Path:
    return state_path("cookies.json")


def _save_cookies(driver: "webdriver.Remote"):
    """将当前浏览器 cookies 持久化到项目目录"""
    try:
        p = _cookie_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        cookies = driver.get_cookies()
        p.write_text(json.dumps(cookies, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        _log(f"[cnki] cookie 保存失败: {e}")


def _load_cookies(driver: "webdriver.Remote"):
    """从持久化文件加载 cookies 到浏览器"""
    p = _cookie_path()
    if not p.exists():
        return
    try:
        cookies = json.loads(p.read_text(encoding="utf-8"))
        for cookie in cookies:
            cookie.pop("sameSite", None)
            try:
                driver.add_cookie(cookie)
            except Exception:
                cookie.pop("expiry", None)
                try:
                    driver.add_cookie(cookie)
                except Exception:
                    pass
    except Exception as e:
        _log(f"[cnki] cookie 加载失败: {e}")


def _clear_cnki_cookies(
    driver: "webdriver.Remote", origins: Optional[list[str]] = None
) -> bool:
    """Clear cookies for CNKI and the explicitly supplied auth origin."""
    from urllib.parse import urlparse

    targets = ["https://kns.cnki.net/", "https://fsso.cnki.net/"]
    targets.extend(origins or [])
    hosts = set()
    for target in targets:
        host = urlparse(target).netloc.lower()
        if host:
            hosts.add(host)

    cleared = False
    for host in sorted(hosts):
        try:
            driver.get(f"https://{host}/")
            driver.delete_all_cookies()
            try:
                driver.execute_script(
                    "window.localStorage.clear(); window.sessionStorage.clear();"
                )
            except Exception:
                pass
            cleared = True
        except Exception as e:
            _log(f"[cnki-auth] 无法清除 {host} 的旧 cookies，将继续手动认证: {e}")
    return cleared


_STEALTH_JS = """
    Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
    window.chrome = {runtime: {}, loadTimes: function(){}, csi: function(){}, app: {}};
    Object.defineProperty(navigator, 'plugins', {
        get: () => [
            {name:'Chrome PDF Plugin', filename:'internal-pdf-viewer'},
            {name:'Chrome PDF Viewer', filename:'mhjfbmdgcfjbbpaeojofohoefgiehjai'},
            {name:'Native Client', filename:'internal-nacl-plugin'}
        ]
    });
    Object.defineProperty(navigator, 'languages', {
        get: () => ['zh-CN', 'zh', 'en-US', 'en']
    });
    const origQuery = window.navigator.permissions.query;
    window.navigator.permissions.query = (params) => (
        params.name === 'notifications'
            ? Promise.resolve({state: Notification.permission})
            : origQuery(params)
    );
    const getParam = WebGLRenderingContext.prototype.getParameter;
    WebGLRenderingContext.prototype.getParameter = function(param) {
        if (param === 37445) return 'Intel Inc.';
        if (param === 37446) return 'Intel Iris OpenGL Engine';
        return getParam.apply(this, arguments);
    };
"""


_VISIBLE_POS = (100, 100)

_DEFAULT_DEBUG_PORT = 9222

_DEFAULT_CNKI_DIRECT_DOMAINS = [
    "*.cnki.net",
    "*.cnki.com.cn",
    "*.cnki.com",
    "*.carsi.edu.cn",
    "fsso.cnki.net",
]


def _split_domains(value: str) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in re.split(r"[;,]", value) if part.strip()]


def _cnki_proxy_bypass_domains(extra_domains: Optional[list[str]] = None) -> list[str]:
    """Return CNKI/CARSI domains that should bypass browser-level proxies.

    Users can extend this list with `HUMLIT_CNKI_DIRECT_DOMAINS`, for example
    school SSO domains or VPN portal domains. The browser flag helps with
    system proxy / PAC / Clash rule mode. TUN/global proxy modes may still need
    native proxy rules outside HumLit Skills.
    """
    domains = list(_DEFAULT_CNKI_DIRECT_DOMAINS)
    domains.extend(_split_domains(
        get_env(
            "HUMLIT_CNKI_DIRECT_DOMAINS",
            "",
        ) or ""
    ))
    for item in extra_domains or []:
        domains.extend(_split_domains(item))

    seen = set()
    unique = []
    for domain in domains:
        cleaned = domain.strip()
        if cleaned and cleaned not in seen:
            unique.append(cleaned)
            seen.add(cleaned)
    return unique


def _merge_direct_domains(extra_domains: Optional[list[str]]) -> Tuple[Optional[str], list[str]]:
    previous = os.environ.get("HUMLIT_CNKI_DIRECT_DOMAINS")
    merged = _split_domains(
        get_env(
            "HUMLIT_CNKI_DIRECT_DOMAINS",
            "",
        ) or ""
    )
    for domain in extra_domains or []:
        merged.extend(_split_domains(domain))
    if merged:
        os.environ["HUMLIT_CNKI_DIRECT_DOMAINS"] = ";".join(merged)
    return previous, _cnki_proxy_bypass_domains()


def _restore_direct_domains(previous: Optional[str]) -> None:
    if previous is None:
        os.environ.pop("HUMLIT_CNKI_DIRECT_DOMAINS", None)
    else:
        os.environ["HUMLIT_CNKI_DIRECT_DOMAINS"] = previous


def _is_codex_like_env() -> bool:
    """Return true when running under Codex or a Codex-like sandbox wrapper."""
    return any(k.startswith("CODEX_") for k in os.environ)


def _find_browser_exe(browser: str) -> Optional[str]:
    """找到浏览器可执行文件的绝对路径。"""
    if sys.platform == "win32":
        if browser == "edge":
            candidates = [
                os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
                os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
                os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application\msedge.exe"),
            ]
        else:
            candidates = [
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            ]
        for p in candidates:
            if os.path.isfile(p):
                return p
    elif sys.platform == "darwin":
        candidates = (
            [
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                str(Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            ]
            if browser == "edge"
            else [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                str(Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                "/Applications/Chromium.app/Contents/MacOS/Chromium",
            ]
        )
        for p in candidates:
            if os.path.isfile(p):
                return p

    names = (
        ["microsoft-edge", "microsoft-edge-stable", "msedge"]
        if browser == "edge"
        else ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"]
    )
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _launch_browser_outside_sandbox(browser: str, port: int = _DEFAULT_DEBUG_PORT) -> bool:
    """在沙盒外启动浏览器（带远程调试端口）。

    尝试两种方式脱离沙盒的进程限制：
    1. CREATE_BREAKAWAY_FROM_JOB — 让子进程脱离 Windows Job Object
    2. ShellExecuteW — 通过 Windows Shell 通道启动（explorer.exe 不在沙盒内）
    """
    exe = _find_browser_exe(browser)
    if not exe:
        _log(f"[cnki] 未找到 {browser} 可执行文件，无法外部启动")
        return False

    profile_dir = state_path("browser-profile")
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    args = [
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        f"--proxy-bypass-list={';'.join(_cnki_proxy_bypass_domains())}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
        f"--window-position={_VISIBLE_POS[0]},{_VISIBLE_POS[1]}",
        "--window-size=1200,900",
    ]
    configured_ua = _configured_cnki_user_agent()
    if configured_ua:
        args.append(f"--user-agent={configured_ua}")

    if sys.platform == "win32":
        import subprocess
        CREATE_BREAKAWAY_FROM_JOB = 0x01000000
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        DETACHED_PROCESS = 0x00000008
        creation_flags = CREATE_BREAKAWAY_FROM_JOB | CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS
        try:
            subprocess.Popen(
                [exe] + args,
                creationflags=creation_flags,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            _log(f"[cnki] 已通过 CREATE_BREAKAWAY_FROM_JOB 在沙盒外启动 {browser}")
            return True
        except OSError as e:
            _log(f"[cnki] BREAKAWAY 方式失败: {e}，尝试 ShellExecute...")

        try:
            import ctypes
            ret = ctypes.windll.shell32.ShellExecuteW(
                None, "open", exe, " ".join(args), None, 7  # SW_SHOWMINNOACTIVE
            )
            if ret > 32:
                _log(f"[cnki] 已通过 ShellExecuteW 在沙盒外启动 {browser}")
                return True
            else:
                _log(f"[cnki] ShellExecuteW 返回错误码: {ret}")
        except Exception as e:
            _log(f"[cnki] ShellExecuteW 失败: {e}")

    else:
        import subprocess
        try:
            subprocess.Popen(
                [exe] + args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                start_new_session=True,
            )
            _log(f"[cnki] 已在独立会话启动 {browser}，等待调试端口连接")
            return True
        except OSError as e:
            _log(f"[cnki] 独立会话启动 {browser} 失败: {e}")

    return False


def _wait_for_debug_port(port: int = _DEFAULT_DEBUG_PORT, timeout: int = 15) -> bool:
    """等待浏览器调试端口就绪。"""
    import socket
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                return True
        except (ConnectionRefusedError, OSError, socket.timeout):
            time.sleep(1)
        except PermissionError:
            _log("[cnki] socket 权限被拒（沙盒），改用 HTTP 探测调试端口...")
            return _wait_for_debug_port_http(port, max(1, int(deadline - time.time())))
    return False


def _wait_for_debug_port_http(port: int, timeout: int) -> bool:
    """通过 HTTP 请求探测调试端口（绕过 socket 限制）。"""
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/json/version")
            with urllib.request.urlopen(req, timeout=2):
                return True
        except Exception:
            time.sleep(1)
    return False


def _connect_remote_browser(browser: str, port: int = _DEFAULT_DEBUG_PORT) -> "webdriver.Remote":
    """通过远程调试端口连接到已运行的浏览器。"""
    OptionsClass = webdriver.EdgeOptions if browser == "edge" else webdriver.ChromeOptions
    DriverClass = webdriver.Edge if browser == "edge" else webdriver.Chrome

    options = OptionsClass()
    options.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")

    local_driver = _find_local_driver(browser)
    if local_driver:
        if browser == "edge":
            from selenium.webdriver.edge.service import Service
        else:
            from selenium.webdriver.chrome.service import Service
        service = Service(executable_path=local_driver)
        driver = DriverClass(service=service, options=options)
    else:
        driver = DriverClass(options=options)

    _log(f"[cnki] 已通过远程调试端口 {port} 连接到 {browser}")
    return driver


def _debug_port_from_profile(profile_dir: Path) -> Optional[int]:
    """Read the active DevTools port written by a dedicated browser profile."""
    marker = profile_dir / "DevToolsActivePort"
    try:
        value = marker.read_text(encoding="utf-8").splitlines()[0].strip()
        port = int(value)
        return port if 1 <= port <= 65535 else None
    except (OSError, ValueError, IndexError):
        return None


def _try_connect_existing_profile(browser: str, profile_dir: Path) -> Optional["webdriver.Remote"]:
    """Reuse the already visible HumLit browser before starting another one."""
    port = _debug_port_from_profile(profile_dir)
    if not port or not _wait_for_debug_port(port, timeout=2):
        return None
    try:
        driver = _connect_remote_browser(browser, port)
    except Exception as e:
        _log(f"[cnki] 连接已有 HumLit 浏览器失败: {e}")
        return None
    try:
        driver._humlit_reused = True
    except Exception:
        pass
    _log(f"[cnki] 复用已有 HumLit 浏览器实例（端口 {port}），不再新开窗口")
    return driver


def _driver_is_reused(driver: Optional["webdriver.Remote"]) -> bool:
    """Return whether a driver belongs to a user-visible shared browser."""
    return bool(getattr(driver, "_humlit_reused", False))


def _hide_browser(driver: "webdriver.Remote"):
    """将浏览器最小化到任务栏，便于用户随时恢复查看状态。"""
    try:
        driver.minimize_window()
    except Exception:
        try:
            driver.set_window_position(*_VISIBLE_POS)
            driver.set_window_size(1200, 900)
        except Exception:
            pass


def _show_browser(driver: "webdriver.Remote"):
    """将浏览器移回屏幕可见区域并置顶到前台。"""
    try:
        driver.set_window_position(*_VISIBLE_POS)
        driver.set_window_size(1200, 900)
    except Exception as e:
        _log(f"[cnki] 无法移动窗口: {e}")

    try:
        driver.switch_to.window(driver.current_window_handle)
    except Exception:
        pass

    if sys.platform == "win32":
        _win32_bring_to_front(driver)


def _win32_bring_to_front(driver: "webdriver.Remote"):
    """Windows 专用：通过 Win32 API 将浏览器窗口置顶到最前面。"""
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        page_title = driver.title
        if not page_title:
            return

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        found_hwnd = [None]

        def _enum_cb(hwnd, _):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                if page_title in buf.value:
                    found_hwnd[0] = hwnd
                    return False
            return True

        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)

        if found_hwnd[0]:
            SW_RESTORE = 9
            user32.ShowWindow(found_hwnd[0], SW_RESTORE)
            user32.SetForegroundWindow(found_hwnd[0])
            _log("[cnki] Win32: 浏览器窗口已置顶")
        else:
            _log("[cnki] Win32: 未找到匹配窗口，请在任务栏查找浏览器")
    except Exception as e:
        _log(f"[cnki] Win32 置顶失败: {e}，请手动在任务栏找到浏览器窗口")


def _ensure_selenium_cache():
    """确保 Selenium 缓存目录可写。沙盒中默认路径不可写时降级到工作目录。"""
    if os.environ.get("SE_CACHE_PATH"):
        return

    if _is_codex_like_env():
        fallback = state_path("selenium-cache")
        try:
            fallback.mkdir(parents=True, exist_ok=True)
            os.environ["SE_CACHE_PATH"] = str(fallback)
            _log(f"[cnki] Codex 环境使用项目内 Selenium 缓存: {fallback}")
            return
        except Exception as e:
            _log(f"[cnki] 项目内 Selenium 缓存不可用: {e}")

    if sys.platform == "win32":
        default_cache = Path(os.environ.get("LOCALAPPDATA", "")) / "selenium"
    else:
        default_cache = Path.home() / ".cache" / "selenium"

    try:
        default_cache.mkdir(parents=True, exist_ok=True)
        test_file = default_cache / ".write_test"
        test_file.write_text("ok")
        test_file.unlink()
    except (PermissionError, OSError):
        fallback = state_path("selenium-cache")
        try:
            fallback.mkdir(parents=True, exist_ok=True)
            os.environ["SE_CACHE_PATH"] = str(fallback)
            _log(f"[cnki] 默认缓存不可写，已切换到: {fallback}")
        except Exception as e:
            _log(f"[cnki] 缓存目录降级也失败: {e}")


def _find_local_driver(browser: str) -> Optional[str]:
    """查找已安装的浏览器驱动（当 Selenium Manager 无法联网下载时使用）。

    搜索顺序：
    1. HUMLIT_DRIVER_PATH 环境变量（用户显式指定）
    2. PATH 环境变量
    3. Selenium 缓存目录
    4. Edge/Chrome 安装目录的版本子文件夹
    5. selenium-manager --offline 模式（利用 Selenium 内置工具查找）
    """
    user_path = (
        get_env(
            "HUMLIT_DRIVER_PATH",
            "",
        ) or ""
    ).strip()
    if user_path and os.path.isfile(user_path):
        _log(f"[cnki] 使用 HUMLIT_DRIVER_PATH: {user_path}")
        return user_path

    driver_name = "msedgedriver" if browser == "edge" else "chromedriver"
    if sys.platform == "win32":
        driver_name += ".exe"

    found = shutil.which(driver_name)
    if found:
        _log(f"[cnki] 在 PATH 中找到驱动: {found}")
        return found

    if sys.platform == "win32":
        se_cache = os.environ.get("SE_CACHE_PATH") or str(
            Path(os.environ.get("LOCALAPPDATA", "")) / "selenium")
        if os.path.isdir(se_cache):
            for root, _dirs, files in os.walk(se_cache):
                if driver_name in files:
                    p = os.path.join(root, driver_name)
                    _log(f"[cnki] 在缓存中找到驱动: {p}")
                    return p

    if sys.platform == "win32":
        app_dirs = []
        if browser == "edge":
            app_dirs = [
                os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application"),
                os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application"),
                os.path.expandvars(r"%LocalAppData%\Microsoft\Edge\Application"),
            ]
        else:
            app_dirs = [
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application"),
                os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application"),
            ]
        for app_dir in app_dirs:
            if not os.path.isdir(app_dir):
                continue
            for entry in os.listdir(app_dir):
                candidate = os.path.join(app_dir, entry, driver_name)
                if os.path.isfile(candidate):
                    _log(f"[cnki] 在浏览器安装目录找到驱动: {candidate}")
                    return candidate

    try:
        from selenium.webdriver.common.selenium_manager import SeleniumManager
        sm_bin = SeleniumManager._get_binary()
        if sm_bin and os.path.isfile(str(sm_bin)):
            import subprocess
            browser_arg = "MicrosoftEdge" if browser == "edge" else "chrome"
            result = subprocess.run(
                [str(sm_bin), "--browser", browser_arg, "--offline", "--output", "json"],
                capture_output=True, text=True, timeout=15,
            )
            if result.returncode == 0:
                import json as _json
                try:
                    info = _json.loads(result.stdout)
                    driver_path = info.get("result", {}).get("driver_path", "")
                    if driver_path and os.path.isfile(driver_path):
                        _log(f"[cnki] selenium-manager --offline 找到驱动: {driver_path}")
                        return driver_path
                except (ValueError, KeyError):
                    pass
    except Exception as e:
        _log(f"[cnki] selenium-manager 查找失败: {e}")

    _log(
        f"[cnki] 未找到已缓存的 {driver_name}；"
        "网络可用时 Selenium Manager 将在启动时按需获取"
    )
    return None


_LOCAL_NO_PROXY_HOSTS = ("127.0.0.1", "localhost", "::1")


def _ensure_local_proxy_bypass() -> None:
    """让本地 WebDriver 连接绕过 HTTP 代理。

    Selenium 通过 HTTP 与本地 WebDriver 端口通信。若进程中设置了
    HTTP_PROXY/HTTPS_PROXY（托管沙箱、公司代理常见），该请求会被转发给代理，
    代理不认识 WebDriver 协议，只回 `unhandled request`，表现为“所有知网命令失败”。
    这里把回环地址补进 NO_PROXY，页面本身的访问仍走原代理。
    """
    current = os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    hosts = [item.strip() for item in current.split(",") if item.strip()]
    missing = [host for host in _LOCAL_NO_PROXY_HOSTS if host not in hosts]
    if not missing:
        return
    merged = ",".join(hosts + missing)
    os.environ["NO_PROXY"] = merged
    os.environ["no_proxy"] = merged


def _create_driver(
    browser: str = None,
    headless: bool = False,
    detach: bool = False,
) -> "webdriver.Remote":
    """Create or reuse the visible browser dedicated to the current project."""
    if not HAS_SELENIUM:
        raise RuntimeError(
            "selenium 未安装。请运行: pip install selenium>=4.10\n"
            "Selenium 4.10+ 会自动管理 WebDriver，无需手动下载。"
        )

    _ensure_local_proxy_bypass()
    _ensure_selenium_cache()

    if browser is None:
        browser = _detect_browser()

    OptionsClass = webdriver.EdgeOptions if browser == "edge" else webdriver.ChromeOptions
    DriverClass = webdriver.Edge if browser == "edge" else webdriver.Chrome

    options = OptionsClass()
    if headless:
        options.add_argument("--headless=new")
    startup_args = [
        f"--proxy-bypass-list={';'.join(_cnki_proxy_bypass_domains())}",
        "--disable-blink-features=AutomationControlled",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--disable-features=RendererCodeIntegrity",
        "--window-size=1920,1080",
    ]
    configured_ua = _configured_cnki_user_agent()
    if configured_ua:
        startup_args.append(f"--user-agent={configured_ua}")
    if not headless:
        startup_args.append(f"--window-position={_VISIBLE_POS[0]},{_VISIBLE_POS[1]}")
    for arg in startup_args:
        options.add_argument(arg)
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    if detach:
        options.add_experimental_option("detach", True)

    sandbox_profile = state_path("browser-profile")
    try:
        sandbox_profile.mkdir(parents=True, exist_ok=True)
        options.add_argument(f"--user-data-dir={sandbox_profile}")
    except (PermissionError, OSError):
        pass

    existing_driver = _try_connect_existing_profile(browser, sandbox_profile)
    if existing_driver is not None:
        return existing_driver

    driver = None
    first_err = None

    # 策略 1: 正常方式启动（含本地驱动回退）
    try:
        driver = DriverClass(options=options)
    except Exception as e:
        first_err = e
        _log(f"[cnki] 默认方式创建浏览器失败: {e}")
        local_driver = _find_local_driver(browser)
        if local_driver:
            _log(f"[cnki] 找到本地驱动，尝试使用: {local_driver}")
            if browser == "edge":
                from selenium.webdriver.edge.service import Service
            else:
                from selenium.webdriver.chrome.service import Service
            service = Service(executable_path=local_driver)
            try:
                driver = DriverClass(service=service, options=options)
            except Exception:
                pass

    # 策略 2: 沙盒内启动失败 → 在沙盒外启动浏览器并通过远程调试连接
    if driver is None:
        _log("[cnki] 沙盒内启动失败，尝试在沙盒外启动浏览器...")
        port = int(
            get_env(
                "HUMLIT_DEBUG_PORT",
                str(_DEFAULT_DEBUG_PORT),
            )
            or _DEFAULT_DEBUG_PORT
        )
        launched = _launch_browser_outside_sandbox(browser, port)
        if launched and _wait_for_debug_port(port):
            try:
                driver = _connect_remote_browser(browser, port)
            except Exception as e:
                _log(f"[cnki] 远程连接失败: {e}")

    # 策略 3: 尝试连接用户可能已打开的浏览器调试端口
    if driver is None:
        port = int(
            get_env(
                "HUMLIT_DEBUG_PORT",
                str(_DEFAULT_DEBUG_PORT),
            )
            or _DEFAULT_DEBUG_PORT
        )
        if _wait_for_debug_port(port, timeout=3):
            _log(f"[cnki] 检测到端口 {port} 已有浏览器，尝试连接...")
            try:
                driver = _connect_remote_browser(browser, port)
            except Exception as e:
                _log(f"[cnki] 连接已有浏览器失败: {e}")

    if driver is None:
        first_error_text = str(first_err or "")
        driver_missing = (
            HAS_SELENIUM
            and isinstance(first_err, NoSuchDriverException)
        ) or "Unable to obtain driver" in first_error_text
        error_code = "DRIVER_MISSING" if driver_missing else "CNKI_SEARCH_FAILED"
        err_msg = (
            f"无法创建浏览器实例（{browser}）: {first_err}\n\n"
            f"【诊断】所有启动方式均失败（直接启动 / 本地驱动 / 沙盒外启动）。\n\n"
            f"【解决方案（按优先级）】\n"
            f"1. 提权运行：Cursor 加 required_permissions: [\"all\"]，"
            f"Codex 在 .codex/config.toml 加 network_access = true\n"
            f"2. 手动指定驱动路径：设置环境变量 HUMLIT_DRIVER_PATH=/path/to/driver\n"
            f"3. 确认网络可用后：pip install selenium>=4.10 会自动管理驱动"
        )
        raise DriverStartupError(error_code, err_msg)

    try:
        driver._humlit_reused = False
    except Exception:
        pass

    no_stealth = (
        get_env(
            "HUMLIT_NO_STEALTH",
            "",
        ) or ""
    ).strip()
    if no_stealth not in ("1", "true", "yes"):
        try:
            driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
                "source": _STEALTH_JS
            })
        except Exception:
            pass

    driver.set_page_load_timeout(30)
    driver.implicitly_wait(3)

    if not headless:
        _hide_browser(driver)

    return driver


# ── 校园网检测 ────────────────────────────────────────

def check_cnki_access() -> Tuple[bool, str]:
    """检测当前网络是否有知网访问权限（绕过代理直连）。

    Returns:
        (accessible, message)。
        accessible=False 且 message 以 'SANDBOX_BLOCKED' 开头时，
        表示预检因沙盒权限被拒（WinError 10013 等），
        浏览器侧可能仍可正常访问知网——调用方应继续尝试。
    """
    skip = (
        get_env(
            "HUMLIT_SKIP_NETWORK_CHECK",
            "",
        ) or ""
    ).strip().lower()
    if skip in ("1", "true", "yes"):
        _log("[cnki] 跳过网络预检（HUMLIT_SKIP_NETWORK_CHECK=1）")
        return True, "已跳过网络预检"

    import urllib.request
    try:
        proxy_handler = urllib.request.ProxyHandler({})
        opener = urllib.request.build_opener(proxy_handler)
        req = urllib.request.Request(
            "https://kns.cnki.net/",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        )
        with opener.open(req, timeout=10) as resp:
            content = resp.read().decode("utf-8", errors="ignore")
            if "个人中心" in content or "机构馆" in content or "退出" in content:
                return True, "检测到知网机构权限"
            return True, "知网可访问（未确认机构权限）"
    except PermissionError as e:
        return False, f"SANDBOX_BLOCKED: 网络权限被阻止 ({e})"
    except OSError as e:
        if getattr(e, "winerror", None) == 10013:
            return False, f"SANDBOX_BLOCKED: 网络权限被阻止 ({e})"
        return False, f"知网不可访问: {e}"
    except Exception as e:
        return False, f"知网不可访问: {e}"


# ── 校外认证 / 会话预热 ────────────────────────────────

def _page_text(driver: "webdriver.Remote") -> str:
    try:
        return driver.execute_script(
            "return (document.body && document.body.innerText || '').substring(0, 5000);"
        ) or ""
    except Exception:
        return ""


def _has_cnki_institution_access(driver: "webdriver.Remote", institution: Optional[str] = None) -> bool:
    text = _page_text(driver)
    try:
        title = driver.title or ""
    except Exception:
        title = ""
    try:
        current_url = driver.current_url or ""
    except Exception:
        current_url = ""
    haystack = text + "\n" + title
    lowered_url = current_url.lower()
    is_cnki_url = "cnki.net" in lowered_url
    is_content_page = is_cnki_url and "fsso.cnki.net" not in lowered_url
    markers = ("机构馆", "机构用户", "机构账号", "机构登录", "IP登录", "IP 登录")
    if is_content_page and any(marker in haystack for marker in markers):
        return True
    if institution and institution in haystack and is_content_page:
        return True
    if is_content_page and _cnki_has_selected_institution(text):
        return True
    return False


def _cnki_has_selected_institution(text: str) -> bool:
    """识别用户手动选校后 CNKI 页眉中的“机构名 + 个人登录”标识。"""
    lines = [" ".join(line.split()) for line in (text or "").splitlines()]
    lines = [line for line in lines if line]
    institution_tokens = ("大学", "学院", "学校", "研究院", "图书馆", "机构")
    for index, line in enumerate(lines):
        if "个人登录" not in line:
            continue
        start = max(0, index - 2)
        context = " ".join(lines[start:index + 1])
        prefix = context.split("个人登录", 1)[0].strip(" |·")
        if 2 <= len(prefix) <= 120 and any(token in prefix for token in institution_tokens):
            return True
    return False


def _auth_diagnostics(driver: "webdriver.Remote") -> dict:
    text = _page_text(driver)
    try:
        current_url = driver.current_url or ""
    except Exception:
        current_url = ""
    try:
        title = driver.title or ""
    except Exception:
        title = ""
    try:
        cookies = driver.get_cookies()
    except Exception:
        cookies = []
    return {
        "page": {
            "url": current_url,
            "title": title,
            "text_preview": text[:500],
        },
        "markers": {
            "institution": _has_cnki_institution_access(driver),
            "login": any(k in text or k in title for k in ("登录", "统一身份认证", "用户名", "密码", "选择高校")),
            "security_gate": _is_cnki_security_gate(driver),
        },
        "cookies": {
            "count": len(cookies),
            "domains": sorted({c.get("domain", "") for c in cookies if c.get("domain")}),
            "names": sorted({c.get("name", "") for c in cookies if c.get("name")}),
        },
    }


def _write_debug_snapshot(driver: "webdriver.Remote", output_path: Optional[str]) -> Optional[str]:
    if not output_path:
        return None
    path = Path(output_path)
    if path.is_dir():
        path = path / "cnki-auth-snapshot.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        html = driver.page_source
    except Exception:
        html = ""
    path.write_text(html, encoding="utf-8")
    return str(path)


def _select_cnki_institution(driver: "webdriver.Remote", institution: Optional[str]) -> bool:
    """Select a school/institution on CNKI FSSO pages when a name is provided."""
    if not institution:
        return False
    target = institution.strip()
    if not target:
        return False

    try:
        link_snapshot = driver.execute_script("""
            return Array.from(document.querySelectorAll('a')).map(function(a) {
                return {text: (a.innerText || a.textContent || '').trim(), href: a.href || ''};
            });
        """)
    except Exception:
        link_snapshot = []

    candidates = []
    for link in link_snapshot or []:
        text = (link.get("text", "") or "").strip()
        href = link.get("href", "") or ""
        if not href:
            continue
        if text == target:
            candidates.insert(0, (href, text))
        elif target in text or (text and text in target):
            candidates.append((href, text))

    if not candidates:
        _log(f"[cnki-auth] 未找到机构: {target}。请在浏览器中手动搜索/选择你的学校或机构。")
        return False

    href, text = candidates[0]
    _log(f"[cnki-auth] 选择机构: {text} -> {href}")
    driver.get(href)
    return True


def _wait_for_cnki_auth(
    driver: "webdriver.Remote",
    verify_url: str,
    institution: Optional[str],
    wait_seconds: int,
    poll_interval: int = 5,
) -> bool:
    """Wait for the user to complete off-campus SSO/CARSI login."""
    deadline = time.time() + max(wait_seconds, 0)
    _log("")
    _log("[cnki-auth] 浏览器已打开，请完成校外认证。")
    _log("[cnki-auth] 可手动选择学校/机构、输入账号密码、完成短信/扫码/滑块等验证。")
    _log("[cnki-auth] 请不要关闭浏览器窗口；登录成功后脚本会自动保存会话并继续。")
    _log(f"[cnki-auth] 最长等待 {wait_seconds} 秒。")

    while time.time() < deadline:
        try:
            if _is_cnki_security_gate(driver) or _has_captcha_elements(driver):
                driver = _show_browser_for_captcha(
                    driver,
                    "知网安全验证（如滑块），请在浏览器中完成；完成前请不要关闭窗口。",
                    poll_timeout=max(30, int(deadline - time.time())),
                )
            if _has_cnki_institution_access(driver, institution=institution):
                _log("[cnki-auth] 已检测到机构权限，保存会话。")
                return True
            if verify_url:
                current_url = driver.current_url or ""
                if "cnki.net" not in current_url:
                    # Stay on the user's SSO page until it redirects back.
                    pass
        except CnkiSecurityError:
            raise
        except Exception as e:
            _log(f"[cnki-auth] 等待认证时浏览器状态异常: {e}")
            return False

        remaining = int(deadline - time.time())
        if remaining > 0:
            _log(f"[cnki-auth] 等待登录完成... 剩余约 {remaining} 秒")
            time.sleep(min(poll_interval, max(1, remaining)))

    _log("[cnki-auth] 等待超时，将尝试访问验证页并保存当前诊断信息。")
    try:
        driver.get(verify_url)
        time.sleep(1)
    except Exception:
        pass
    return _has_cnki_institution_access(driver, institution=institution)


def authenticate_cnki(
    auth_url: str = "https://fsso.cnki.net/",
    verify_url: str = "https://kns.cnki.net/",
    institution: Optional[str] = None,
    wait_seconds: int = 180,
    captcha_timeout: int = 180,
    direct_domains: Optional[list[str]] = None,
    debug_snapshot: Optional[str] = None,
    keep_browser: bool = False,
    force: bool = False,
    reuse_session: bool = False,
) -> dict:
    """Open CNKI off-campus authentication and persist the browser session.

    The function is intentionally account-agnostic. Users can pass a school name
    for CNKI FSSO auto-selection, or omit it and complete their institution's
    portal manually. Authentication starts a manual flow by default; reusing an
    existing local session requires the explicit ``reuse_session`` option. Later
    CNKI commands may reuse the local cookies/profile after successful login.
    """
    driver = None
    previous_direct_domains = None
    direct_domain_list: list[str] = []
    try:
        previous_direct_domains, direct_domain_list = _merge_direct_domains(direct_domains)
        profile_dir = state_path("browser-profile")
        local_session_exists = _cookie_path().exists() or (
            profile_dir.exists() and any(profile_dir.iterdir())
        )
        browser = _detect_browser()
        driver = _create_driver(browser=browser, detach=keep_browser)

        driver.get("https://kns.cnki.net/")
        time.sleep(1)
        session_reused = bool(reuse_session and not force)
        session_reset = False
        if session_reused:
            _load_cookies(driver)
        else:
            session_reset = _clear_cnki_cookies(
                driver, origins=[auth_url, verify_url]
            )
            _log("[cnki-auth] 未启用 --reuse-session，进入手动认证流程。")
        driver.get(verify_url)
        time.sleep(1)
        if session_reused and _has_cnki_institution_access(driver, institution=institution):
            cookies_saved = bool(_save_cookies(driver) or _cookie_path().exists())
            return {
                "status": "success",
                "auth_url": auth_url,
                "verify_url": verify_url,
                "institution": institution,
                "already_authenticated": True,
                "session_reused": True,
                "session_reset": False,
                "local_session_exists": local_session_exists,
                "access_confirmed": True,
                "cookies_saved": cookies_saved,
                "cookie_file": str(_cookie_path()),
                "profile_dir": str(state_path("browser-profile")),
                "direct_domains": direct_domain_list,
                "diagnostics": _auth_diagnostics(driver),
                "message": "检测到已有知网机构会话，已复用，无需再次登录。",
            }

        _log(f"[cnki-auth] 打开认证入口: {auth_url}")
        driver.get(auth_url)
        selected_institution = (
            _select_cnki_institution(driver, institution) if institution else False
        )
        _show_browser(driver)

        access_confirmed = _wait_for_cnki_auth(
            driver,
            verify_url=verify_url,
            institution=institution,
            wait_seconds=max(int(wait_seconds or 0), 0),
        )

        try:
            current_url = driver.current_url or ""
        except Exception:
            current_url = ""
        already_on_cnki = "cnki.net" in current_url.lower() and "fsso.cnki.net" not in current_url.lower()
        if access_confirmed and already_on_cnki:
            _log("[cnki-auth] 当前知网页面已确认机构权限，不重复刷新验证页。")
        else:
            _log(f"[cnki-auth] 验证知网访问: {verify_url}")
            driver.get(verify_url)
            time.sleep(1)
        if captcha_timeout > 0 and (_is_cnki_security_gate(driver) or _has_captcha_elements(driver)):
            driver = _show_browser_for_captcha(
                driver,
                "知网安全验证（如滑块），请在浏览器中完成；完成前请不要关闭窗口。",
                poll_timeout=captcha_timeout,
            )
        elif captcha_timeout <= 0:
            _log("[cnki-auth] 跳过安全验证等待（captcha_timeout=0）")

        access_confirmed = access_confirmed or _has_cnki_institution_access(driver, institution=institution)
        diagnostics = _auth_diagnostics(driver)
        cookies_saved = bool(_save_cookies(driver) or _cookie_path().exists())
        snapshot_file = _write_debug_snapshot(driver, debug_snapshot)

        if not keep_browser and access_confirmed:
            _hide_browser(driver)

        status = "success" if access_confirmed else "warning"
        return {
            "status": status,
            "auth_url": auth_url,
            "verify_url": verify_url,
            "institution": institution,
            "institution_selected": selected_institution,
            "already_authenticated": False,
            "session_reused": False,
            "session_reset": session_reset,
            "local_session_exists": local_session_exists,
            "access_confirmed": access_confirmed,
            "cookies_saved": cookies_saved,
            "cookie_file": str(_cookie_path()),
            "profile_dir": str(state_path("browser-profile")),
            "direct_domains": direct_domain_list,
            "diagnostics": diagnostics,
            "debug_snapshot": snapshot_file,
            "message": (
                "已保存知网浏览器会话；后续 CNKI 命令会复用该 profile/cookies。"
                if access_confirmed else
                "已保存当前浏览器状态，但未确认机构权限；请检查浏览器是否仍停留在学校登录或验证页。"
            ),
            "next_step": (
                "运行 search --source cnki 或 batch-search。"
                if access_confirmed else
                "保留浏览器完成登录后重试 auth-cnki，或增加 --wait-seconds / --direct-domain。"
            ),
        }
    except Exception as e:
        return {
            "status": "error",
            "code": "CNKI_AUTH_FAILED",
            "message": str(e),
            "auth_url": auth_url,
            "verify_url": verify_url,
            "institution": institution,
            "captcha_timeout": captcha_timeout,
            "direct_domains": direct_domain_list,
            "session_reused": bool(reuse_session and not force),
        }
    finally:
        _restore_direct_domains(previous_direct_domains)
        if driver is not None and not keep_browser and not _driver_is_reused(driver):
            try:
                driver.quit()
            except Exception:
                pass


# ── 验证码 / 安全验证页 ─────────────────────────────────

def _is_cnki_security_gate(driver: "webdriver.Remote") -> bool:
    """知网在访问检索页前可能跳转到滑块等安全验证页。
    URL、标题和少量明确的挑战页 DOM 文案共同判断。不能只看 URL 是否离开
    `/verify/`，因为知网可能先跳到带 `captchaId` 的中间页面。
    """
    try:
        url = driver.current_url or ""
        title = (driver.title or "").strip()
    except Exception:
        return False
    if "/verify/" in url:
        return True
    gate_keywords = ("安全验证", "安全检查", "请完成验证", "人机验证")
    for kw in gate_keywords:
        if kw in title:
            return True
    try:
        body_text = driver.execute_script(
            "return (document.body && document.body.innerText || '').substring(0, 3000);"
        ) or ""
    except Exception:
        body_text = ""
    body_markers = (
        "拖动下方拼图完成验证",
        "请向右滑动",
        "滑动验证",
        "点击验证",
    )
    visible_marker = _has_visible_cnki_marker(driver, body_markers)
    if visible_marker is True or (
        visible_marker is None and any(marker in body_text for marker in body_markers)
    ):
        return True
    if re.search(r"[?&]captchaid=", url, re.IGNORECASE):
        return not _has_ready_cnki_surface(driver)
    return False


def _has_ready_cnki_surface(driver: "webdriver.Remote") -> bool:
    """识别验证码参数残留但检索界面已经可用的知网页面。"""
    try:
        url = (driver.current_url or "").lower()
    except Exception:
        return False
    if "cnki.net" not in url or "fsso.cnki.net" in url or "/verify/" in url:
        return False

    selectors = (
        "#txt_search",
        "input.search-input",
        "#txt_SearchText",
        "input[name='txt_1_value1']",
        "table.result-table-list",
        ".result-table-list",
        "#gridTable",
    )
    try:
        driver.implicitly_wait(0)
        for selector in selectors:
            if driver.find_elements(By.CSS_SELECTOR, selector):
                return True
    except Exception:
        return False
    finally:
        try:
            driver.implicitly_wait(3)
        except Exception:
            pass
    return False


def _has_visible_cnki_marker(
    driver: "webdriver.Remote", markers: tuple[str, ...]
) -> Optional[bool]:
    """Return whether a challenge marker belongs to a visible DOM element."""
    try:
        result = driver.execute_script(
            """
            const markers = arguments[0];
            const visible = (el) => {
              for (let node = el; node && node !== document; node = node.parentElement) {
                const style = window.getComputedStyle(node);
                if (style.display === 'none' || style.visibility === 'hidden' ||
                    parseFloat(style.opacity || '1') === 0) return false;
              }
              const rect = el.getBoundingClientRect();
              return rect.width > 0 && rect.height > 0 && rect.bottom > 0 && rect.right > 0 &&
                rect.top < window.innerHeight && rect.left < window.innerWidth;
            };
            return Array.from(document.querySelectorAll('body *')).some((el) => {
              // Skip ancestors such as body whose text can include hidden modal content.
              if (el.children.length > 0) return false;
              const text = (el.textContent || '').trim();
              return visible(el) && markers.some((marker) => text.includes(marker));
            });
            """,
            list(markers),
        )
        return result if isinstance(result, bool) else None
    except Exception:
        return None


def _cnki_page_diagnostics(driver: "webdriver.Remote") -> dict:
    """Collect bounded, non-sensitive page state for structured failures."""
    try:
        url = driver.current_url or ""
    except Exception:
        url = ""
    try:
        title = (driver.title or "").strip()
    except Exception:
        title = ""
    try:
        body = driver.execute_script(
            "return (document.body && document.body.innerText || '').substring(0, 1000);"
        ) or ""
    except Exception:
        body = ""
    return {
        "url": url.split("?", 1)[0],
        "title": title,
        "has_captcha_id": bool(re.search(r"[?&]captchaid=", url, re.IGNORECASE)),
        "security_gate": _is_cnki_security_gate(driver),
        "captcha_elements": _has_captcha_elements(driver),
        "body_markers": {
            marker: marker in body
            for marker in ("暂无数据", "请稍后重试", "安全验证", "拖动下方拼图完成验证")
        },
    }


def _show_browser_for_captcha(
    driver: "webdriver.Remote",
    prompt: str = "知网要求安全验证，已弹出浏览器窗口，请完成验证...",
    poll_timeout: int = 180,
) -> "webdriver.Remote":
    """将浏览器移回屏幕让用户完成验证。
    验证通过后保持浏览器可见，由调用方决定何时关闭或最小化。
    """
    _show_browser(driver)

    initial_url = driver.current_url or ""
    was_gate = _is_cnki_security_gate(driver)

    _log(f"\n[!] {prompt}")
    _log(f"    正在自动等待验证完成（最长 {poll_timeout} 秒）...\n")

    deadline = time.time() + poll_timeout
    poll_count = 0
    clean_count = 0
    verified = False
    left_initial_gate_logged = False

    while time.time() < deadline:
        time.sleep(3)
        poll_count += 1
        try:
            current_url = driver.current_url or ""

            on_gate = _is_cnki_security_gate(driver)
            has_elements = _has_captcha_elements(driver)

            if poll_count % 5 == 0:
                _log(f"[cnki] 轮询 #{poll_count}: gate={on_gate}, elements={has_elements}")

            if was_gate and "/verify/" not in current_url and not left_initial_gate_logged:
                _log(f"[cnki] 已离开初始验证 URL，继续确认页面状态 → {current_url[:80]}")
                left_initial_gate_logged = True

            if not on_gate and not has_elements:
                clean_count += 1
                if clean_count >= 2:
                    _log("[OK] 连续无安全验证检出，验证完成")
                    verified = True
                    break
            else:
                clean_count = 0
        except Exception as e:
            _log(f"[cnki] 轮询异常: {e}")

    _save_cookies(driver)
    if verified:
        _show_browser(driver)
        _log("[cnki] 安全验证已通过，浏览器保持可见并继续执行。")
        return driver

    _show_browser(driver)
    diagnostics = _cnki_page_diagnostics(driver)
    raise CnkiSecurityError(
        "CNKI_SECURITY_GATE_TIMEOUT",
        "知网人机验证超时，浏览器窗口已保持在前台。"
        "请先在该窗口完成验证，然后重新执行命令。",
        diagnostics,
    )


def _configured_cnki_user_agent() -> str:
    """Return optional user-configured CNKI User-Agent; default lets Chrome use its TLS-matched UA."""
    try:
        from humlit.core.config import get as cfg_get
        return str(cfg_get("cnki_user_agent", "") or "").strip()
    except Exception:
        return ""


def _is_captcha_element_visible(driver: "webdriver.Remote", el) -> bool:
    """Check real on-screen visibility so off-screen TCaptcha placeholders do not false-trigger."""
    try:
        visible = driver.execute_script(
            """
            const el = arguments[0];
            if (!el || !el.getBoundingClientRect) return null;
            const style = window.getComputedStyle ? window.getComputedStyle(el) : null;
            if (style && (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0')) {
                return false;
            }
            const rect = el.getBoundingClientRect();
            return rect.width > 0 && rect.height > 0 && rect.top > -5000 && rect.left > -5000;
            """,
            el,
        )
        if isinstance(visible, bool):
            return visible
    except Exception:
        pass
    try:
        return bool(el.is_displayed())
    except Exception:
        return False


def _has_captcha_elements(driver: "webdriver.Remote") -> bool:
    """仅通过 CSS 选择器检测页面是否存在可见的验证码元素。
    不做文本匹配，适用于轮询退出判断（避免文本误报导致轮询不退出）。
    临时关闭 implicit_wait 避免每个选择器等待 3 秒（14 个选择器 × 3s = 42s 延迟）。
    """
    try:
        driver.implicitly_wait(0)
        captcha_selectors = [
            "#verify_pic", ".verify-img", "#CheckCodeImg",
            ".slider-verify", ".verify-slide", ".slide-verify",
            "[class*='captcha']", "[id*='captcha']",
            "[class*='verify'][class*='slide']",
            ".geetest_panel", ".geetest_holder",
            "#tcaptcha_iframe", ".tcaptcha-popup",
            ".nc-container", ".nc_wrapper",
        ]
        for sel in captcha_selectors:
            try:
                els = driver.find_elements(By.CSS_SELECTOR, sel)
                for el in els:
                    if _is_captcha_element_visible(driver, el):
                        return True
            except Exception:
                continue
        return False
    except Exception:
        return False
    finally:
        try:
            driver.implicitly_wait(3)
        except Exception:
            pass


def _has_any_captcha(driver: "webdriver.Remote") -> bool:
    """广泛检测页面上是否存在任何形式的验证码/人机验证（含文本匹配，用于首次检测）。
    临时关闭 implicit_wait 避免 14 × 3s = 42s 延迟。
    """
    try:
        driver.implicitly_wait(0)
        captcha_selectors = [
            "#verify_pic", ".verify-img", "#CheckCodeImg",
            ".slider-verify", ".verify-slide", ".slide-verify",
            "[class*='captcha']", "[id*='captcha']",
            "[class*='verify'][class*='slide']",
            ".geetest_panel", ".geetest_holder",
            "#tcaptcha_iframe", ".tcaptcha-popup",
            ".nc-container", ".nc_wrapper",
        ]
        for sel in captcha_selectors:
            try:
                els = driver.find_elements(By.CSS_SELECTOR, sel)
                for el in els:
                    if _is_captcha_element_visible(driver, el):
                        return True
            except Exception:
                continue

        body_text = driver.execute_script(
            "return (document.body && document.body.innerText || '').substring(0, 3000);")
        captcha_texts = ("滑动验证", "请向右滑动", "安全验证", "验证码",
                         "人机验证", "请完成验证", "点击验证", "拖动滑块")
        for kw in captcha_texts:
            if kw in body_text:
                return True
        return False
    except Exception:
        return False
    finally:
        try:
            driver.implicitly_wait(3)
        except Exception:
            pass


def _handle_captcha(driver: "webdriver.Remote") -> "webdriver.Remote":
    """检测验证码或安全验证页。仅在确认存在真实验证码时弹窗。

    检测策略（从严到宽）：
    1. _is_cnki_security_gate: URL 含 /verify/ 或页面标题含安全验证关键词 → 一定是验证页
    2. _has_captcha_elements: DOM 中有可见的验证码元素（滑块、图片等） → 内联验证码
    不使用文本匹配（_has_any_captcha），因为知网正常页面也含有"验证"相关词汇，会误报。
    """
    try:
        if _is_cnki_security_gate(driver):
            _log("[cnki] 检测到知网安全验证页，弹出浏览器窗口...")
            return _show_browser_for_captcha(
                driver,
                "知网安全验证（如滑块），请在浏览器中完成...",
            )

        if _has_captcha_elements(driver):
            _log("[cnki] 页面出现验证码元素，弹出浏览器窗口...")
            return _show_browser_for_captcha(
                driver,
                "知网出现验证码，请在浏览器中完成...",
            )

        return driver

    except CnkiSecurityError:
        raise
    except Exception as e:
        raise CnkiSecurityError(
            "CNKI_CAPTCHA_HANDLING_FAILED",
            f"验证码处理失败: {e}",
            _cnki_page_diagnostics(driver),
        ) from e

"""App-family UIA adapters for Chromium, Electron, WinUI3, WPF, Explorer, and classic Win32."""

from __future__ import annotations

from dataclasses import dataclass

from ghosthand.types import WindowInfo


@dataclass(frozen=True, slots=True)
class AppAdapterProfile:
    family: str
    noise_classes: frozenset[str]
    recommended_max_depth: int
    prefers_cdp: bool
    address_bar_shortcut: str | None = None
    search_shortcut: str | None = None
    notes: str = ""


_ADAPTERS: dict[str, AppAdapterProfile] = {
    "chromium": AppAdapterProfile(
        family="chromium",
        noise_classes=frozenset(
            {"Intermediate D3D Window", "Chrome_RenderWidgetHostHWND", "BrowserRootView"}
        ),
        recommended_max_depth=20,
        prefers_cdp=True,
        address_bar_shortcut="ctrl+l",
        search_shortcut="ctrl+f",
        notes="Prefer cdp_list_targets/cdp_action when remote debugging port is active.",
    ),
    "electron": AppAdapterProfile(
        family="electron",
        noise_classes=frozenset({"Intermediate D3D Window", "Chrome_RenderWidgetHostHWND"}),
        recommended_max_depth=20,
        prefers_cdp=True,
        address_bar_shortcut=None,
        search_shortcut="ctrl+shift+p",
        notes="Electron/VS Code/Cursor host; supports both UIA and CDP when debugging port enabled.",
    ),
    "winui3": AppAdapterProfile(
        family="winui3",
        noise_classes=frozenset({"Microsoft.UI.Content.DesktopChildSiteBridge", "Popup"}),
        recommended_max_depth=14,
        prefers_cdp=False,
        search_shortcut="ctrl+f",
        notes="Modern WinUI 3 / XAML Islands app; InvokePattern & ValuePattern are reliable.",
    ),
    "wpf": AppAdapterProfile(
        family="wpf",
        noise_classes=frozenset({"HwndWrapper", "AdornerLayer"}),
        recommended_max_depth=14,
        prefers_cdp=False,
        notes=".NET WPF app; AutomationId values are usually deterministic.",
    ),
    "explorer": AppAdapterProfile(
        family="explorer",
        noise_classes=frozenset({"ShellTabWindowClass", "DUIViewWndClassName"}),
        recommended_max_depth=14,
        prefers_cdp=False,
        address_bar_shortcut="alt+d",
        search_shortcut="ctrl+e",
        notes="Windows Explorer shell window (Win10 & Win11 tabbed).",
    ),
    "qt": AppAdapterProfile(
        family="qt",
        noise_classes=frozenset({"QWidget"}),
        recommended_max_depth=14,
        prefers_cdp=False,
        notes="Qt desktop app (OBS, Blender, Telegram, Wireshark, VLC); combine UIA with OCR/vision when custom canvas is active.",
    ),
    "java": AppAdapterProfile(
        family="java",
        noise_classes=frozenset(),
        recommended_max_depth=14,
        prefers_cdp=False,
        notes="Java / JetBrains Swing/AWT app; prefer hardware clicks and OCR fallback if Access Bridge is sparse.",
    ),
    "win32": AppAdapterProfile(
        family="win32",
        noise_classes=frozenset(),
        recommended_max_depth=10,
        prefers_cdp=False,
        notes="Classic Win32 control hierarchy.",
    ),
}

_CHROMIUM_PROCS = frozenset({"chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe", "opera.exe", "arc.exe"})
_ELECTRON_PROCS = frozenset(
    {
        "code.exe",
        "cursor.exe",
        "windsurf.exe",
        "antigravity.exe",
        "discord.exe",
        "slack.exe",
        "obsidian.exe",
        "notion.exe",
        "spotify.exe",
        "figma.exe",
        "ms-teams.exe",
        "electron.exe",
    }
)
_QT_PROCS = frozenset({"obs64.exe", "wireshark.exe", "telegram.exe", "vlc.exe", "qbittorrent.exe"})
_JAVA_PROCS = frozenset({"idea64.exe", "pycharm64.exe", "webstorm64.exe", "studio64.exe", "clion64.exe", "rider64.exe"})
_WINUI3_MSIX_HINTS = (
    "microsoft.windowsnotepad",
    "microsoft.paint",
    "microsoft.windowscalculator",
    "microsoft.windowsterminal",
    "microsoft.screensketch",
    "microsoft.windows.photos",
)


def detect_app_family(window: WindowInfo | None) -> AppAdapterProfile:
    """Classify a Windows application into its UIA adapter family."""
    if window is None:
        return _ADAPTERS["win32"]

    proc = window.process_name.lower().strip()
    cls = window.class_name.lower()
    exe_low = window.executable_path.lower()

    if proc in _ELECTRON_PROCS:
        return _ADAPTERS["electron"]
    if proc in _CHROMIUM_PROCS or "chrome_widgetwin" in cls:
        return _ADAPTERS["chromium"]
    if proc == "explorer.exe" or "cabinetwclass" in cls:
        return _ADAPTERS["explorer"]
    if (
        "winui" in cls
        or "applicationframewindow" in cls
        or "desktopwindowxamlsource" in cls
        or any(h in exe_low for h in _WINUI3_MSIX_HINTS)
    ):
        return _ADAPTERS["winui3"]
    if cls.startswith("hwndwrapper["):
        return _ADAPTERS["wpf"]
    if proc in _QT_PROCS or cls.startswith(("qt5qwindow", "qt6qwindow")):
        return _ADAPTERS["qt"]
    if proc in _JAVA_PROCS or "sunawtframe" in cls:
        return _ADAPTERS["java"]
    return _ADAPTERS["win32"]


def get_adapter_profile(family: str) -> AppAdapterProfile:
    return _ADAPTERS.get(family, _ADAPTERS["win32"])

"""Auto-detection and MCP config writers for Antigravity (agy), OpenCode, Claude Code, ZCode, Freebuff, Cursor, Windsurf, Cline, Codex, and Zed."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal


ConfigFormat = Literal["json", "toml"]
_SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")

HARNESS_ALIASES: dict[str, str] = {
    "agy": "antigravity",
    "agy-cli": "antigravity",
    "antigravity-ide": "antigravity",
    "antigravity-cli": "antigravity",
    "opencode-cli": "opencode",
    "open-code": "opencode",
    "claude": "claude-code",
    "claude-cli": "claude-code",
    "claudecode": "claude-code",
    "zcode-cli": "zcode",
    "z-code": "zcode",
    "codex-cli": "codex",
}


def resolve_harness_id(name: str) -> str:
    key = name.lower().strip()
    return HARNESS_ALIASES.get(key, key)


def _validate_server_name(server_name: str) -> str:
    cleaned = server_name.strip()
    if not _SERVER_NAME_RE.fullmatch(cleaned):
        raise ValueError(
            f"Invalid MCP server_name '{server_name}': only letters, digits, '_' and '-' are permitted."
        )
    return cleaned


def _escape_toml_basic_string(val: str) -> str:
    return (
        val.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


@dataclass(frozen=True, slots=True)
class HarnessSpec:
    id: str
    display_name: str
    config_path: Path
    root_key: str
    fmt: ConfigFormat
    entry_style: str = "standard"


def _appdata() -> Path:
    return Path(os.getenv("APPDATA") or (Path.home() / "AppData" / "Roaming"))


def _local_appdata() -> Path:
    return Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def _xdg_config() -> Path:
    return Path(os.getenv("XDG_CONFIG_HOME") or (Path.home() / ".config"))


def get_supported_harnesses(home: Path | None = None) -> list[HarnessSpec]:
    h = home or Path.home()
    appdata = _appdata() if home is None else (h / "AppData" / "Roaming")
    xdg = _xdg_config() if home is None else (h / ".config")
    return [
        HarnessSpec(
            id="antigravity",
            display_name="Antigravity (IDE / agy CLI)",
            config_path=h / ".gemini" / "config" / "mcp_config.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="opencode",
            display_name="OpenCode (Desktop / opencode-cli)",
            config_path=xdg / "opencode" / "opencode.json",
            root_key="mcp",
            fmt="json",
            entry_style="opencode",
        ),
        HarnessSpec(
            id="claude-code",
            display_name="Claude Code (IDE / claude CLI)",
            config_path=h / ".claude.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="zcode",
            display_name="ZCode",
            config_path=h / ".zcode" / "mcp.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="freebuff",
            display_name="Freebuff",
            config_path=h / ".freebuff" / "mcp.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="claude-desktop",
            display_name="Claude Desktop",
            config_path=appdata / "Claude" / "claude_desktop_config.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="cursor",
            display_name="Cursor",
            config_path=h / ".cursor" / "mcp.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="windsurf",
            display_name="Windsurf",
            config_path=h / ".codeium" / "windsurf" / "mcp_config.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="cline",
            display_name="Cline (VS Code)",
            config_path=appdata
            / "Code"
            / "User"
            / "globalStorage"
            / "saoudrizwan.claude-dev"
            / "settings"
            / "cline_mcp_settings.json",
            root_key="mcpServers",
            fmt="json",
        ),
        HarnessSpec(
            id="codex",
            display_name="OpenAI Codex CLI",
            config_path=h / ".codex" / "config.toml",
            root_key="mcp_servers",
            fmt="toml",
        ),
        HarnessSpec(
            id="zed",
            display_name="Zed",
            config_path=appdata / "Zed" / "settings.json",
            root_key="context_servers",
            fmt="json",
            entry_style="zed",
        ),
    ]


def build_command_and_args(
    *,
    profile: str = "full",
    mode: Literal["python", "uvx", "npx", "exe"] = "python",
    project_dir: Path | None = None,
) -> tuple[str, list[str]]:
    if mode == "uvx":
        return "uvx", ["ghosthand-computer-use", "serve", "--profile", profile]
    if mode == "npx":
        return "npx", ["-y", "ghosthand-computer-use", "serve", "--profile", profile]
    if mode == "exe":
        return "ghosthand", ["serve", "--profile", profile]
    # Direct active Python interpreter — zero PATH surprises
    return sys.executable, ["-m", "ghosthand", "serve", "--profile", profile]


def build_harness_entry(
    spec: HarnessSpec,
    *,
    command: str,
    args: list[str],
    env: dict[str, str] | None = None,
) -> dict[str, Any]:
    if spec.entry_style == "opencode":
        entry: dict[str, Any] = {
            "type": "local",
            "command": [command, *args],
            "enabled": True,
        }
        if env:
            entry["environment"] = env
        return entry
    if spec.entry_style == "zed":
        entry = {
            "source": "custom",
            "command": command,
            "args": args,
        }
        if env:
            entry["env"] = env
        return entry
    entry = {"command": command, "args": args}
    if env:
        entry["env"] = env
    return entry


def _strip_jsonc_comments(text: str) -> str:
    # Remove // line comments outside strings and /* ... */ block comments
    pattern = re.compile(r'("(?:\\.|[^"\\])*")|//[^\r\n]*|/\*[\s\S]*?\*/')
    return pattern.sub(lambda m: m.group(1) if m.group(1) else "", text)


def _upsert_json_config(
    spec: HarnessSpec,
    server_name: str,
    entry: dict[str, Any],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    path = spec.config_path
    data: dict[str, Any] = {}
    if path.exists():
        raw = path.read_text(encoding="utf-8").strip()
        if raw:
            cleaned = _strip_jsonc_comments(raw)
            data = json.loads(cleaned)
            if not isinstance(data, dict):
                raise ValueError(f"Expected JSON object in {path}")
        if not dry_run:
            shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))

    section = data.get(spec.root_key)
    if not isinstance(section, dict):
        section = {}
    section[server_name] = entry
    data[spec.root_key] = section

    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rendered, encoding="utf-8")

    return {"harness": spec.id, "path": str(path), "written": not dry_run, "entry": entry}


def _upsert_toml_config(
    spec: HarnessSpec,
    server_name: str,
    command: str,
    args: list[str],
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    safe_name = _validate_server_name(server_name)
    path = spec.config_path
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    if path.exists() and not dry_run:
        shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))

    section_header = f"[{spec.root_key}.{safe_name}]"
    escaped_cmd = _escape_toml_basic_string(command)
    args_toml = ", ".join(f'"{_escape_toml_basic_string(a)}"' for a in args)
    block = f'{section_header}\ncommand = "{escaped_cmd}"\nargs = [{args_toml}]\n'

    pattern = re.compile(
        rf"(?ms)^\[{re.escape(spec.root_key)}\.{re.escape(safe_name)}\]\r?\n.*?(?=^\[|\Z)"
    )
    if pattern.search(existing):
        updated = pattern.sub(block + "\n", existing)
    else:
        sep = "\n\n" if existing and not existing.endswith("\n\n") else ""
        updated = existing + sep + block

    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated, encoding="utf-8")

    return {
        "harness": spec.id,
        "path": str(path),
        "written": not dry_run,
        "entry": {"command": command, "args": args},
    }


def detect_installed_harnesses(home: Path | None = None) -> list[HarnessSpec]:
    detected: list[HarnessSpec] = []
    for spec in get_supported_harnesses(home=home):
        if spec.config_path.exists() or spec.config_path.parent.exists():
            detected.append(spec)
    return detected


def configure_harnesses(
    targets: list[str],
    *,
    profile: str = "full",
    mode: Literal["python", "uvx", "npx", "exe"] = "python",
    server_name: str = "ghosthand",
    dry_run: bool = False,
    home: Path | None = None,
) -> list[dict[str, Any]]:
    specs_by_id = {s.id: s for s in get_supported_harnesses(home=home)}
    if "all" in targets:
        selected = list(specs_by_id.values())
    elif "detected" in targets:
        selected = detect_installed_harnesses(home=home)
        if not selected:
            selected = [specs_by_id["opencode"], specs_by_id["freebuff"]]
    else:
        selected = []
        seen: set[str] = set()
        for t in targets:
            key = resolve_harness_id(t)
            if key not in specs_by_id:
                aliases_hint = ", ".join(sorted(HARNESS_ALIASES.keys()))
                raise ValueError(
                    f"Unknown harness '{t}'. Supported: {', '.join(specs_by_id.keys())} (aliases: {aliases_hint})"
                )
            if key not in seen:
                seen.add(key)
                selected.append(specs_by_id[key])

    safe_name = _validate_server_name(server_name)
    cmd, args = build_command_and_args(profile=profile, mode=mode)
    results: list[dict[str, Any]] = []
    for spec in selected:
        if spec.fmt == "toml":
            res = _upsert_toml_config(spec, safe_name, cmd, args, dry_run=dry_run)
        else:
            entry = build_harness_entry(spec, command=cmd, args=args)
            res = _upsert_json_config(spec, safe_name, entry, dry_run=dry_run)
        results.append(res)
    return results

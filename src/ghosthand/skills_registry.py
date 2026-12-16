"""Bundled Agent Skills registry and cross-harness installer for GhostHand Computer Use."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil

_SAFE_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

SKILL_TARGET_ALIASES: dict[str, str] = {
    "agy": "antigravity",
    "agy-cli": "antigravity",
    "antigravity-ide": "antigravity",
    "claude-code": "claude",
    "claude-cli": "claude",
    "claudecode": "claude",
    "opencode-cli": "opencode",
    "open-code": "opencode",
    "zcode-cli": "zcode",
    "z-code": "zcode",
    "codex-cli": "codex",
    "freebuff": "agents",
}


@dataclass(frozen=True, slots=True)
class BundledSkill:
    name: str
    description: str
    path: Path
    content: str


def _parse_frontmatter(text: str, fallback_name: str) -> tuple[str, str]:
    name = fallback_name
    desc = ""
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            if ":" in line:
                k, v = line.split(":", 1)
                key = k.strip().lower()
                val = v.strip().strip('"').strip("'")
                if key == "name" and val:
                    name = val
                elif key == "description" and val:
                    desc = val
    return name, desc


def get_bundled_skills_dir() -> Path:
    """Locate bundled skills directory across editable repo installs and packaged wheels."""
    pkg_dir = Path(__file__).resolve().parent
    wheel_skills = pkg_dir / "bundled_skills"
    if wheel_skills.is_dir():
        return wheel_skills
    repo_skills = pkg_dir.parents[1] / "skills"
    if repo_skills.is_dir():
        return repo_skills
    return repo_skills


def list_bundled_skills(skills_dir: Path | None = None) -> list[BundledSkill]:
    """Return all bundled GhostHand Agent Skills sorted deterministically by name."""
    root = skills_dir or get_bundled_skills_dir()
    if not root.is_dir():
        return []
    found: list[BundledSkill] = []
    for entry in sorted(root.iterdir(), key=lambda p: p.name):
        if not entry.is_dir() or not _SAFE_SKILL_NAME_RE.fullmatch(entry.name):
            continue
        skill_md = entry / "SKILL.md"
        if not skill_md.is_file():
            continue
        content = skill_md.read_text(encoding="utf-8")
        name, desc = _parse_frontmatter(content, entry.name)
        found.append(BundledSkill(name=name, description=desc, path=skill_md, content=content))
    return found


def get_bundled_skill(name: str, skills_dir: Path | None = None) -> BundledSkill | None:
    target = name.strip().lower()
    for skill in list_bundled_skills(skills_dir):
        if skill.name.lower() == target or skill.path.parent.name.lower() == target:
            return skill
    return None


def resolve_skill_target(target: str) -> str:
    key = target.strip().lower()
    return SKILL_TARGET_ALIASES.get(key, key)


def get_skill_install_targets(home: Path | None = None) -> dict[str, Path]:
    """Map standard AI harness skill roots for Windows 10/11 & cross-platform agents."""
    h = home or Path.home()
    xdg = Path(os.getenv("XDG_CONFIG_HOME") or (h / ".config")) if home is None else (h / ".config")
    return {
        "agents": h / ".agents" / "skills",
        "antigravity": h / ".gemini" / "config" / "skills",
        "opencode": xdg / "opencode" / "skills",
        "claude": h / ".claude" / "skills",
        "zcode": h / ".zcode" / "skills",
        "cursor": h / ".cursor" / "skills",
        "codex": h / ".codex" / "skills",
    }


def install_bundled_skills(
    targets: Sequence[str] = ("agents", "antigravity"),
    *,
    home: Path | None = None,
    skills_dir: Path | None = None,
    overwrite: bool = True,
    dry_run: bool = False,
) -> list[dict[str, str | bool]]:
    """Copy all bundled GhostHand SKILL.md folders into selected agent harness skill directories."""
    all_targets = get_skill_install_targets(home=home)
    raw_targets = [t.strip().lower() for t in targets]
    if "all" in raw_targets:
        requested = list(all_targets.keys())
    else:
        requested = []
        seen: set[str] = set()
        for t in raw_targets:
            resolved = resolve_skill_target(t)
            if resolved not in seen:
                seen.add(resolved)
                requested.append(resolved)
    skills = list_bundled_skills(skills_dir=skills_dir)

    results: list[dict[str, str | bool]] = []
    for target_id in requested:
        dest_root = all_targets.get(target_id)
        if dest_root is None:
            raise ValueError(
                f"Unknown skill target '{target_id}'. Supported: {', '.join(all_targets.keys())}, all"
            )
        for skill in skills:
            folder_name = skill.path.parent.name
            if not _SAFE_SKILL_NAME_RE.fullmatch(folder_name):
                continue
            dest_file = dest_root / folder_name / "SKILL.md"
            written = False
            if not dry_run and (overwrite or not dest_file.exists()):
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(skill.path, dest_file)
                written = True
            results.append(
                {
                    "target": target_id,
                    "skill": skill.name,
                    "path": str(dest_file),
                    "written": written,
                }
            )
    return results

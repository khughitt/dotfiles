#!/usr/bin/env python3

import json
import plistlib
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def load_jsonc(path):
    """Parse JSON that opencode reads as JSONC.

    Only whole-line ``//`` comments are dropped: a trailing-comment strip
    would also cut the ``https://`` inside plugin URLs.
    """
    lines = path.read_text().splitlines()
    return json.loads("\n".join(
        line for line in lines if not line.lstrip().startswith("//")))


PLACEHOLDER = re.compile(r"{{colors\.([a-z0-9_]+)\.default\.hex}}")
NOCTALIA_ROLES = frozenset(
    """
    background error error_container inverse_on_surface inverse_primary
    inverse_surface on_background on_error on_error_container on_primary
    on_primary_container on_primary_fixed on_primary_fixed_variant on_secondary
    on_secondary_container on_secondary_fixed on_secondary_fixed_variant
    on_surface on_surface_variant on_tertiary on_tertiary_container
    on_tertiary_fixed on_tertiary_fixed_variant outline outline_variant primary
    primary_container primary_fixed primary_fixed_dim scrim secondary
    secondary_container secondary_fixed secondary_fixed_dim shadow surface
    surface_bright surface_container surface_container_high
    surface_container_highest surface_container_low surface_container_lowest
    surface_dim surface_variant tertiary tertiary_container tertiary_fixed
    tertiary_fixed_dim
    """.split()
)


def render(path: Path) -> bytes:
    text = path.read_text()
    roles = sorted(set(PLACEHOLDER.findall(text)))
    assert roles, f"no Noctalia placeholders in {path}"
    assert set(roles) <= NOCTALIA_ROLES, f"unknown Noctalia role in {path}"
    for index, role in enumerate(roles, 1):
        text = text.replace(
            f"{{{{colors.{role}.default.hex}}}}", f"#{index:06x}"
        )
    assert "{{" not in text, f"unresolved placeholder in {path}"
    return text.encode()


def test_claude_theme():
    claude_path = ROOT / "noctalia/templates/claude.json"
    overrides = json.loads(claude_path.read_text())["overrides"]
    assert overrides["diffAdded"] == "#022800"
    assert overrides["diffAddedDimmed"] == "#022800"
    assert overrides["diffRemoved"] == "#3d0100"
    assert overrides["diffRemovedDimmed"] == "#3d0100"
    assert overrides["selectionBg"] == "{{colors.primary_container.default.hex}}"

    claude = json.loads(render(claude_path))
    assert claude["name"] == "Noctalia"
    assert claude["base"] == "dark"
    assert {
        "claude",
        "text",
        "inactive",
        "success",
        "error",
        "warning",
        "promptBorder",
        "planMode",
        "diffAdded",
        "diffRemoved",
    } <= claude["overrides"].keys()


def test_codex_theme():
    codex = plistlib.loads(render(ROOT / "noctalia/templates/codex.tmTheme"))
    assert codex["name"] == "Noctalia"
    assert codex["settings"][0]["settings"]["foreground"].startswith("#")
    assert codex["settings"][0]["settings"]["background"].startswith("#")
    for scope in ["comment", "keyword", "string"]:
        assert any(scope in entry.get("scope", "") for entry in codex["settings"]), scope
    scopes = {
        entry["scope"]: entry["settings"]
        for entry in codex["settings"]
        if "scope" in entry
    }
    assert scopes["markup.inserted"]["background"] == "#022800"
    assert scopes["markup.deleted"]["background"] == "#3d0100"


def test_opencode_selects_the_generated_theme():
    assert "tui" not in load_jsonc(ROOT / "opencode/opencode.json")
    assert load_jsonc(ROOT / "opencode/cli.json")["theme"]["name"] == "noctalia"
    root_ignore = (ROOT / ".gitignore").read_text().splitlines()
    assert root_ignore.count("opencode/themes/noctalia.json") == 1


def test_crush_is_transparent():
    crush_lines = (ROOT / "crush/crushrc").read_text().splitlines()
    assert crush_lines.count("option ui transparent true") == 1

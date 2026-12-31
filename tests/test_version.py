import re
from pathlib import Path

ADDON = Path(__file__).resolve().parent.parent / "vicohome_mqtt"


def test_bridge_version_matches_config():
    # The bridge reports VERSION in MQTT discovery and its status topic; it must match the add-on.
    config = re.search(r'^version:\s*"([^"]+)"', (ADDON / "config.yaml").read_text(), re.M).group(1)
    bridge = re.search(r'^VERSION = "([^"]+)"', (ADDON / "app" / "bridge.py").read_text(), re.M).group(1)
    assert bridge == config


def test_changelog_has_current_version():
    config = re.search(r'^version:\s*"([^"]+)"', (ADDON / "config.yaml").read_text(), re.M).group(1)
    changelog = (ADDON / "CHANGELOG.md").read_text()
    if "-dev." in config:  # an edge build: its changes wait under "Unreleased" for the release
        assert "## Unreleased\n" in changelog
    else:
        assert f"## {config}\n" in changelog


def test_version_is_a_release_or_an_edge_build():
    config = re.search(r'^version:\s*"([^"]+)"', (ADDON / "config.yaml").read_text(), re.M).group(1)
    assert re.fullmatch(r"\d+\.\d+\.\d+(-dev\.\d+)?", config), config


def test_image_is_the_one_the_publish_workflow_pushes():
    # Home Assistant pulls <image>:<version>, so a renamed package would leave every install without an image.
    image = re.search(r'^image:\s*"([^"]+)"', (ADDON / "config.yaml").read_text(), re.M).group(1)
    workflow = (ADDON.parent / ".github" / "workflows" / "publish.yml").read_text()
    assert f'ghcr.io/${{OWNER,,}}/{image.rsplit("/", 1)[1]}"' in workflow
    assert image == image.lower()

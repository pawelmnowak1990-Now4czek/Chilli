"""Browser extension: one code base for Chrome, Edge and Safari (macOS and iOS).

The manifest must point only at files that exist, and background.js must start in a browser
without the contextMenus API (Safari on iOS), where it switches the toolbar button to the popup.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

EXTENSION = Path(__file__).resolve().parent.parent / "extension"
# Safari's copy of manifest.json (in the Xcode project): the shared one plus nativeMessaging.
SAFARI_MANIFEST = EXTENSION.parent / "safari" / "Chilli" / "Shared (Extension)" / "manifest.json"


def manifest() -> dict:
    return json.loads((EXTENSION / "manifest.json").read_text())


def test_manifest_points_only_at_existing_files() -> None:
    data = manifest()
    assert data["manifest_version"] == 3
    files = [data["background"]["service_worker"], data["options_ui"]["page"], "popup.html", "popup.js"]
    files += list(data["icons"].values()) + list(data["action"]["default_icon"].values())
    for name in files:
        assert (EXTENSION / name).is_file(), name


def test_description_fits_app_store_limit() -> None:
    # App Store validation rejects a Safari extension whose description is over 112 characters
    # (Chrome allows 132).
    assert len(manifest()["description"]) <= 112


def test_chrome_manifest_has_no_native_messaging() -> None:
    # nativeMessaging would add an install warning in Chrome and a new store review; only Safari needs it.
    assert "nativeMessaging" not in manifest()["permissions"]


def test_safari_manifest_is_the_shared_one_plus_native_messaging() -> None:
    # Two files, one content: a change to extension/manifest.json must be copied to Safari's file.
    safari = json.loads(SAFARI_MANIFEST.read_text())
    expected = manifest()
    expected["permissions"] = expected["permissions"] + ["nativeMessaging"]
    assert safari == expected


def test_toolbar_button_has_no_static_popup() -> None:
    # A popup in the manifest would replace the one-click save in Chrome, Edge and Safari on macOS.
    assert "default_popup" not in manifest()["action"]


# Loads background.js with a stand-in `chrome` object and reports what it registered.
# Only what runs at load time is stubbed: listeners are recorded, not called.
# With `node -e`, process.argv[1] is the first argument after the code.
NODE_HARNESS = r"""
const fs = require("fs");
// variant: "<menus|no-menus>:<os>", e.g. "menus:ios" is Safari on iPhone (menu object, no menu).
const [menus, os] = process.argv[2].split(":");
const calls = [];
const listener = (name) => ({ addListener: () => calls.push(name) });
const chrome = {
  runtime: {
    onInstalled: listener("onInstalled"), onMessage: listener("onMessage"), openOptionsPage() {},
    getPlatformInfo: () => Promise.resolve({ os }),
  },
  action: { onClicked: listener("onClicked"), setPopup: (o) => calls.push("setPopup:" + o.popup) },
  commands: { onCommand: listener("onCommand") },
  tabs: { onActivated: listener("onActivated"), onUpdated: listener("onUpdated") },
  storage: { local: {} },
};
if (menus === "menus") chrome.contextMenus = { onClicked: listener("menus.onClicked") };
new Function("chrome", fs.readFileSync(process.argv[1], "utf8"))(chrome);
// The popup is set after getPlatformInfo answers: report once pending promises have run.
setTimeout(() => console.log(JSON.stringify(calls)), 0);
"""


def run_background(variant: str) -> list[str]:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    out = subprocess.run(
        [node, "-e", NODE_HARNESS, str(EXTENSION / "background.js"), variant],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def test_background_without_menus_uses_popup() -> None:
    calls = run_background("no-menus:ios")  # Safari on iOS without the menu object
    assert "setPopup:popup.html" in calls
    assert "onMessage" in calls


def test_background_on_iphone_uses_popup_even_with_menu_object() -> None:
    # Safari on iPhone has a contextMenus object, but the menu never shows: the popup must win.
    calls = run_background("menus:ios")
    assert "setPopup:popup.html" in calls


def test_background_with_menus_keeps_one_click_save() -> None:
    calls = run_background("menus:mac")  # Chrome, Edge, Safari on macOS
    assert not any(c.startswith("setPopup") for c in calls)
    assert "menus.onClicked" in calls
    assert "onClicked" in calls

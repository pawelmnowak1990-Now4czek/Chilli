"""The service and both browser extension manifests carry the same version, so a release
(the zip attached by .github/workflows/release-extension.yml) never ships a mismatched extension."""

import json
from pathlib import Path

from app import __version__

ROOT = Path(__file__).resolve().parent.parent


def test_extension_manifests_match_service_version():
    for manifest in ("extension/manifest.json", "safari/Chilli/Shared (Extension)/manifest.json"):
        assert json.loads((ROOT / manifest).read_text())["version"] == __version__, manifest

"""Pinned dependencies: every install (Docker image, CI, a contributor's venv) uses the exact versions
in constraints.txt. Without the pins, an install a month from now would pull other library versions
than the ones tested (docs/dev/41-pinned-dependencies.md)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _names(path: Path) -> list[str]:
    """Package names from a requirements file: comments, options (-c) and extras like [standard] removed."""
    names = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        names.append(_normalise(re.split(r"[\[<>=!~ ]", line, maxsplit=1)[0]))
    return names


def _normalise(name: str) -> str:
    # pip treats "Typing_Extensions" and "typing-extensions" as the same package
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins() -> dict[str, str]:
    pins = {}
    for line in (ROOT / "constraints.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+==[A-Za-z0-9_.+\-]+", line), f"not an exact pin: {line!r}"
        name, version = line.split("==")
        assert _normalise(name) not in pins, f"pinned twice: {name}"
        pins[_normalise(name)] = version
    return pins


def test_both_requirement_files_load_the_constraints() -> None:
    for name in ("requirements.txt", "requirements-dev.txt"):
        first = (ROOT / name).read_text().splitlines()[0]
        assert first.split("#", 1)[0].strip() == "-c constraints.txt", name


def test_every_listed_package_has_an_exact_version() -> None:
    pins = _pins()
    listed = _names(ROOT / "requirements.txt") + _names(ROOT / "requirements-dev.txt")
    missing = sorted(set(listed) - set(pins))
    assert not missing, f"add these to constraints.txt: {missing}"


def test_docker_image_copies_the_constraints_before_installing() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text()
    copy = re.search(r"^COPY .*requirements\.txt.*$", dockerfile, re.MULTILINE)
    assert copy and "constraints.txt" in copy.group(0)
    assert dockerfile.index(copy.group(0)) < dockerfile.index("pip install")

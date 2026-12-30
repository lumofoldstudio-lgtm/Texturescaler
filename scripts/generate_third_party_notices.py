"""Sammelt die Lizenztexte aller mitgelieferten Fremdpakete.

Schreibt ``src-tauri/resources/THIRD_PARTY_LICENSES.txt``. Tauri legt die Datei
in den Installer. Nach jeder Änderung an Abhängigkeiten neu erzeugen:

    python scripts/generate_third_party_notices.py

Voraussetzung: ``requirements/dev.txt`` und ``npm ci`` sind installiert.
"""

from __future__ import annotations

import importlib.metadata
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "src-tauri" / "resources" / "THIRD_PARTY_LICENSES.txt"
RUST_TARGET = "x86_64-pc-windows-msvc"
_LICENSE_NAME = re.compile(r"^(licen[sc]e|copying|notice|unlicense)", re.IGNORECASE)
_NOT_TEXT = {".xml", ".py", ".pyc", ".json", ".html"}


class Package(NamedTuple):
    source: str
    name: str
    version: str
    license: str
    texts: tuple[str, ...]

    @property
    def title(self) -> str:
        return f"{self.name} {self.version} ({self.source}, {self.license})"


def _read(paths: list[Path]) -> tuple[str, ...]:
    texts = {
        "\n".join(line.rstrip() for line in path.read_text("utf-8", "replace").splitlines()).strip()
        for path in sorted(paths)
        if path.is_file() and path.suffix.lower() not in _NOT_TEXT
    }
    return tuple(sorted(texts))


def _license_files(folder: Path) -> list[Path]:
    return [path for path in folder.iterdir() if _LICENSE_NAME.match(path.name)]


def python_packages() -> list[Package]:
    text = (ROOT / "requirements" / "runtime.txt").read_text("utf-8")
    result = [
        Package(
            "Python",
            "CPython",
            sys.version.split()[0],
            "PSF-2.0",
            _read([Path(sys.base_prefix) / "LICENSE.txt"]),
        )
    ]
    for name, marker in re.findall(r"^([A-Za-z0-9_.-]+)==[^ ]+(.*)$", text, re.MULTILINE):
        try:
            dist = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError:
            if ";" not in marker:
                raise
            continue  # gehört zu einer anderen Plattform
        meta = dist.metadata
        classifiers = [
            c.rpartition(" :: ")[2] for c in meta.get_all("Classifier", []) if "License ::" in c
        ]
        license_name = (
            meta.get("License-Expression")
            or ", ".join(classifiers)
            or (meta.get("License") or "siehe Text").splitlines()[0]
        )
        files = [
            Path(str(dist.locate_file(file)))
            for file in dist.files or []
            if _LICENSE_NAME.match(file.name)
        ]
        result.append(Package("Python", meta["Name"], dist.version, license_name, _read(files)))
    return result


def npm_packages() -> list[Package]:
    lock = json.loads((ROOT / "package-lock.json").read_text("utf-8"))
    result = []
    for location, entry in lock["packages"].items():
        folder = ROOT / location
        if not location or entry.get("dev") or not folder.is_dir():
            continue
        name = location.rpartition("node_modules/")[2]
        license_name = entry.get("license", "siehe Text")
        result.append(
            Package("npm", name, entry["version"], license_name, _read(_license_files(folder)))
        )
    return result


def rust_packages() -> list[Package]:
    command = ["cargo", "metadata", "--format-version", "1", "--locked"]
    command += ["--filter-platform", RUST_TARGET]
    completed = subprocess.run(command, cwd=ROOT / "src-tauri", capture_output=True, check=True)
    data = json.loads(completed.stdout)
    packages = {package["id"]: package for package in data["packages"]}
    nodes = {node["id"]: node for node in data["resolve"]["nodes"]}
    root = data["resolve"]["root"]
    seen, stack = {root}, [root]
    while stack:
        for dep in nodes[stack.pop()]["deps"]:
            # ``kind: null`` heißt normale Abhängigkeit, also Teil des Programms.
            if dep["pkg"] not in seen and any(kind["kind"] is None for kind in dep["dep_kinds"]):
                seen.add(dep["pkg"])
                stack.append(dep["pkg"])
    result = []
    for package_id in seen - {root}:
        package = packages[package_id]
        folder = Path(package["manifest_path"]).parent
        license_name = package["license"] or "siehe Text"
        result.append(
            Package(
                "Rust",
                package["name"],
                package["version"],
                license_name,
                _read(_license_files(folder)),
            )
        )
    return result


def render(packages: list[Package]) -> str:
    packages = sorted(packages, key=lambda p: (p.source, p.name.lower(), p.version))
    users: dict[str, list[str]] = defaultdict(list)
    for package in packages:
        for text in package.texts:
            users[text].append(package.title)
    lines = [
        "TextureScaler enthält Software von Dritten. Übersicht und Lizenztexte.",
        "Erzeugt mit scripts/generate_third_party_notices.py.",
        "",
        *(f"- {p.title}{'' if p.texts else ' [ohne Lizenzdatei im Paket]'}" for p in packages),
    ]
    for text, titles in users.items():
        lines += ["", "=" * 78, *titles, "-" * 78, text]
    return "\n".join(lines) + "\n"


def main() -> int:
    packages = python_packages() + npm_packages() + rust_packages()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(render(packages), encoding="utf-8", newline="\n")
    missing = [package.title for package in packages if not package.texts]
    print(f"{len(packages)} Pakete -> {OUTPUT.relative_to(ROOT)}")
    for title in missing:
        print(f"ohne Lizenzdatei: {title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

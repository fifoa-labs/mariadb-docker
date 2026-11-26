#!/usr/bin/env python3
"""Fast, network-free validation of image source and version metadata."""
import json
from pathlib import Path
import py_compile
import re
import unittest
ROOT = Path(__file__).resolve().parents[1]
matrix = json.loads((ROOT / "versions.json").read_text())
assert matrix["schema"] == 1
assert matrix["engine"] in ("mysql","mariadb")
assert matrix["platforms"] == ["linux/amd64","linux/arm64"]
assert matrix["default_major"] in matrix["versions"]
for major, entry in matrix["versions"].items():
    assert major.isdecimal() and re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", entry["version"])
    dockerfile = ROOT / entry["dockerfile"]
    assert dockerfile.is_file()
    assert "FROM ${BASE_IMAGE}" in dockerfile.read_text()
py_compile.compile(str(ROOT / matrix["engine"] / "maintenance/_sourced/maintenance.py"), doraise=True)
py_compile.compile(str(ROOT / "tools/images.py"), doraise=True)
suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"))
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful():
    raise SystemExit(1)
print("PASS: source, version matrix and unit tests")

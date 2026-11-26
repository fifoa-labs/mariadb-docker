#!/usr/bin/env python3
"""Local-only image builds and explicitly gated GHCR publication."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = json.loads((ROOT / "versions.json").read_text())
ENGINE = SETTINGS["engine"]
OUTPUT = SETTINGS["image_repository"]

def run(command: list[str]) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)

def tag(major: str) -> str:
    return f"{OUTPUT}:{SETTINGS['versions'][major]['version']}-dev"

def check_release() -> None:
    if subprocess.check_output(["git", "branch", "--show-current"], cwd=ROOT, text=True).strip() != "main":
        raise RuntimeError("Publication requires main.")
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip():
        raise RuntimeError("Publication requires a clean working tree.")
    local = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    remote_lines = subprocess.check_output(
        ["git", "ls-remote", "origin", "refs/heads/main"], cwd=ROOT, text=True
    ).splitlines()
    if len(remote_lines) != 1 or len(remote_lines[0].split()) != 2:
        raise RuntimeError("Unable to verify GitHub main ref for publication.")
    remote = remote_lines[0].split()[0]
    if local != remote:
        raise RuntimeError("HEAD must equal verified GitHub main. Fetch/review first.")

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["matrix", "build", "publish", "scan"])
    parser.add_argument("--major")
    parser.add_argument("--platform", default=os.getenv("PLATFORM") or
                        ("linux/arm64" if platform.machine().lower() in ("arm64","aarch64") else "linux/amd64"))
    args = parser.parse_args()
    if args.action == "matrix":
        for major, item in SETTINGS["versions"].items():
            print(f"{ENGINE} {major}: {item['version']} from {item['base_image']}")
        return
    majors = [args.major] if args.major else list(SETTINGS["versions"])
    if any(m not in SETTINGS["versions"] for m in majors):
        parser.error("Unknown major version.")
    if args.action == "publish":
        check_release()
        run(["make", "check"])
    for major in majors:
        item = SETTINGS["versions"][major]
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        labels = ["--build-arg", f"REVISION={revision}", "--build-arg", f"MARIADB_PATCH={item['version']}"]
        if args.action == "scan":
            run(["trivy", "image", "--image-src", "docker", "--severity", "HIGH,CRITICAL", tag(major)])
        elif args.action == "build":
            run([
                "docker", "buildx", "build", "--pull", "--load",
                "--platform", args.platform, "--build-arg", f"BASE_IMAGE={item['base_image']}",
                *labels, "-f", item["dockerfile"], "-t", tag(major), ".",
            ])
        else:
            tags = [f"{OUTPUT}:{item['version']}", f"{OUTPUT}:{item['version'].rsplit('.', 1)[0]}", f"{OUTPUT}:{major}"]
            if major == SETTINGS["default_major"]:
                tags.append(f"{OUTPUT}:latest")
            command = [
                "docker", "buildx", "build", "--pull", "--push",
                "--platform", ",".join(SETTINGS["platforms"]),
                "--build-arg", f"BASE_IMAGE={item['base_image']}",
                *labels, "-f", item["dockerfile"],
            ]
            for t in tags:
                command.extend(["-t", t])
            run(command + ["."])
            run(["docker", "buildx", "imagetools", "inspect", tags[0]])

if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
        sys.exit(f"ERROR: {exc}")

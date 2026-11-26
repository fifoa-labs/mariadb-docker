#!/usr/bin/env python3
"""Manual validation-only Git review; never fetches, stages, rebases or pushes."""
import subprocess
import sys

def git(*parts):
    return subprocess.run(["git", *parts], capture_output=True, text=True, check=False)

def check() -> None:
    branch = git("symbolic-ref", "--quiet", "--short", "HEAD")
    if branch.returncode or branch.stdout.strip() in ("", "main", "master"):
        raise RuntimeError("Run pre-push only from a named feature branch, not main/detached HEAD.")
    base = "refs/remotes/origin/main"
    if git("rev-parse", "--verify", "--quiet", base).returncode:
        raise RuntimeError("No local base ref. Fetch origin main explicitly before pre-push.")
    if git("merge-base", base, "HEAD").returncode:
        raise RuntimeError("Current feature branch has no known common ancestor with main.")
    if git("diff", "--name-only", "--diff-filter=U").stdout.strip():
        raise RuntimeError("Resolve Git merge conflicts before pre-push.")
    for parts in (
        ("diff", "--check", base + "...HEAD"),
        ("diff", "--cached", "--check"),
        ("diff", "--check"),
    ):
        result = git(*parts)
        if result.returncode:
            raise RuntimeError(f"Git patch check failed: {' '.join(parts)}\n{result.stderr}{result.stdout}")
    untracked = git("ls-files", "--others", "--exclude-standard").stdout.strip()
    if untracked:
        print(f"NOTICE: untracked nonignored files are not checked:\n{untracked}")
    print(f"PASS: feature branch {branch.stdout.strip()} against {base}; committed/staged/unstaged patches clean")

if __name__ == "__main__":
    try:
        check()
    except RuntimeError as error:
        sys.exit(f"ERROR: {error}")

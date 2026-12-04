"""Verify working-tree line endings against the repository's .gitattributes policy."""
from __future__ import annotations

import subprocess
from pathlib import Path


CHECKED_EXTENSIONS = {".py", ".md", ".yml", ".yaml", ".json", ".txt", ".ps1", ".bat", ".cmd"}


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"], check=True, capture_output=True
    )
    return [Path(item) for item in result.stdout.decode().split("\0") if item]


def main() -> int:
    violations: list[str] = []
    for path in tracked_files():
        suffix = path.suffix.lower()
        if suffix not in CHECKED_EXTENSIONS or not path.is_file():
            continue
        data = path.read_bytes()
        if b"\x00" in data:
            continue
        normalized = data.replace(b"\r\n", b"")
        if b"\r" in normalized:
            violations.append(f"{path}: mixed/old-style line endings")
    attributes = Path(".gitattributes")
    if not attributes.is_file():
        violations.append(".gitattributes: missing repository line-ending policy")
    else:
        policy = attributes.read_text(encoding="utf-8")
        for required in ("*.py text eol=lf", "*.md text eol=lf", "*.ps1 text eol=crlf"):
            if required not in policy:
                violations.append(f".gitattributes: missing {required}")
    if violations:
        print("\n".join(violations))
        return 1
    print("Line-ending policy passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

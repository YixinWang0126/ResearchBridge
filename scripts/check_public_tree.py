"""Reject common credential and private deployment markers in release candidates."""

import ipaddress
from pathlib import Path
import re
import subprocess
import sys


MAX_FILE = 1024 * 1024
FORBIDDEN = {
    "private key": r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----",
    "credential": r"\b(?:sk-[\w-]{20,}|gh[pousr]_[\w]{20,}|github_pat_[\w]{20,}|AIza[\w-]{25,}|xox[baprs]-[\w-]{20,})\b",
    "tunnel or internal app identifier": r"\b(?:tun" + r"nel_|asdk_app_)[A-Za-z0-9_-]{12,}\b",
    "literal bearer": r"(?i)\bBearer[ \t]+[A-Za-z0-9._~-]{25,}\b",
    "host path": r"/(?:home|data|Users)/[a-zA-Z0-9_.-]+(?:/|\b)",
    "private project name": "koop" + "cache",
}
IPV4 = re.compile(r"(?<![\w.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![\w.])")
SECRET_FILE = re.compile(r"(^|/)(?:\.env(?:$|\.)|id_(?:rsa|ed25519)(?:$|\.)|credentials(?:$|\.))")
PRIVATE_SUFFIXES = {".db", ".sqlite", ".sqlite3", ".pem", ".key", ".zip", ".tar", ".whl"}


def issues(root, names):
    for name in names:
        path = root / name
        if path.name.startswith(".env") or SECRET_FILE.search(name) or path.suffix in PRIVATE_SUFFIXES:
            yield name, "private filename"
            continue
        if path.is_symlink() or not path.is_file() or root not in path.resolve().parents:
            yield name, "not a regular release file"
            continue
        if path.stat().st_size > MAX_FILE:
            yield name, "file exceeds the public scan limit"
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError:
            yield name, "non-text file requires manual review"
            continue
        for reason, pattern in FORBIDDEN.items():
            if re.search(pattern, text, re.IGNORECASE):
                yield name, reason
        for match in IPV4.finditer(text):
            try:
                address = ipaddress.ip_address(match.group())
            except ValueError:
                continue
            if not address.is_loopback:
                yield name, "non-loopback IP literal"
                break


def committed_paths(staged):
    if staged:
        command = ["git", "ls-files", "-z", "--cached"]
    else:
        command = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"]
    return sorted(set(subprocess.check_output(command).decode().split("\x00")) - {""})


def main():
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="Scan the exact Git index blobs")
    args = parser.parse_args()
    root = Path.cwd().resolve()
    if Path(subprocess.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip()) != root:
        parser.error("Run from the repository root")
    names = committed_paths(args.staged)
    if args.staged:
        from tempfile import TemporaryDirectory

        with TemporaryDirectory(prefix="researchbridge-release-") as directory:
            prefix = str(Path(directory)) + "/"
            subprocess.run(["git", "checkout-index", "--all", "--prefix=" + prefix], check=True)
            failures = list(issues(Path(directory), names))
    else:
        failures = list(issues(root, names))
    for name, reason in failures:
        print(f"{name}: {reason}", file=sys.stderr)
    if not failures:
        print(f"Checked {len(names)} candidate files")
    return int(bool(failures) or not names)


if __name__ == "__main__":
    raise SystemExit(main())

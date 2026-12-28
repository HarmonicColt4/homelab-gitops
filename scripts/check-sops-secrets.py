#!/usr/bin/env python3
"""Fail when a tracked SOPS secret file is unencrypted, has no creation rule, or has a plaintext secret key."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOPS_RULE = re.compile(r"^\s*-\s*path_regex:\s*(.+?)\s*$")
KEY_LINE = re.compile(r"^(?:-\s+)?([A-Za-z0-9_.-]+)\s*[:=]\s*(.*)$")
SECRET_KEY = re.compile(
    r"(TOKEN|SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|AUTHORIZATION|PRIVATE_KEY|"
    r"ACCESS_KEY|CLIENT_SECRET|ENCRYPTION_KEY|LICENSE_KEY|WEBHOOK|CREDENTIAL)",
    re.IGNORECASE,
)
SKIP_KEYS = {
    "credentials",
    "secretname",
    "secretnamespace",
    "secretkeyref",
    "existingsecret",
    "secretpath",
    "secretref",
}
PLACEHOLDERS = {"sk-no-key-required", "REPLACE_ME", "PLACEHOLDER", "changeme"}


def tracked_files() -> list[str]:
    out = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def creation_rules() -> list[re.Pattern[str]]:
    rules: list[re.Pattern[str]] = []
    for line in (ROOT / ".sops.yaml").read_text(encoding="utf-8").splitlines():
        match = SOPS_RULE.match(line)
        if match:
            rules.append(re.compile(match.group(1)))
    return rules


def is_secret_file(path: str) -> bool:
    if not path.endswith((".env", ".yml", ".yaml")):
        return False
    if Path(path).name == "kustomization.yml":
        return False
    return ".enc." in path or "/secrets/" in path or path.startswith("secrets/")


def main() -> int:
    rules = creation_rules()
    errors: list[str] = []
    for rel in tracked_files():
        if not is_secret_file(rel):
            continue
        path = ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if not ("ENC[AES256_GCM" in text or "BEGIN AGE ENCRYPTED FILE" in text or "\nsops:" in text or text.startswith("sops:")):
            errors.append(f"{rel}: secret file is not SOPS-encrypted")
            continue
        if not any(rule.search(rel) for rule in rules):
            errors.append(f"{rel}: no matching creation rule in .sops.yaml")
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            match = KEY_LINE.match(stripped)
            if not match:
                continue
            key, value = match.group(1), match.group(2).strip().strip("\"'")
            lowered = key.lower()
            if lowered.startswith("sops_") or lowered in SKIP_KEYS:
                continue
            if not SECRET_KEY.search(key):
                continue
            if lowered.endswith(("_url", "_uri", "_host", "_endpoint", "url", "uri", "host", "endpoint")):
                continue
            if not value or value in {"|", ">", "true", "false", "null", "~", "[]", "{}"}:
                continue
            if value in PLACEHOLDERS:
                continue
            if value.startswith(("ENC[", "age1", "$", "{", "<", "http://", "https://", "/", "./")):
                continue
            errors.append(f"{rel}:{lineno}: plaintext value for secret-like key {key!r}")
    if errors:
        print("\n".join(errors))
        return 1
    print("SOPS secret checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())

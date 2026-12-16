"""Read bounded local experiment bundles and verify their attestation."""

import hashlib
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator

MAX_FILE = 256 * 1024
ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}(?![\s\S])"
# Earlier importers accepted one trailing newline. Preserve exact lookups for those stored IDs.
STORED_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,63}\n?(?![\s\S])"
FILES = ("manifest.json", "metrics.json", "report.md")
DECISIONS = ("GO", "NO_GO", "INCONCLUSIVE")
MANIFEST = {
    "type": "object",
    "properties": {
        **{key: {"type": "string", "pattern": ID_PATTERN} for key in ("experiment_id", "topic", "producer")},
        **{key: {"type": "string", "minLength": 1, "maxLength": 1000}
           for key in ("title", "hypothesis", "conditions", "cost_basis")},
        "decision": {"enum": list(DECISIONS)},
    },
    "required": ["experiment_id", "topic", "title", "hypothesis", "conditions", "cost_basis", "decision", "producer"],
    "additionalProperties": False,
}


def encode(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check_id(value, *, existing=False):
    pattern = STORED_ID_PATTERN if existing else ID_PATTERN
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError("Expected a lowercase ID of at most 64 characters")
    return value


def read_file(directory: Path, name: str):
    path = directory / name
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular {name}")
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ValueError(f"{name} exceeds the bundle size limit")
    return data


def parse_bundle(directory: Path, *, historical=False):
    raw = {name: read_file(directory, name) for name in FILES}
    manifest = json.loads(raw["manifest.json"])
    Draft202012Validator(MANIFEST).validate(manifest)
    metrics = json.loads(raw["metrics.json"])
    if not isinstance(metrics, dict) or not metrics:
        raise ValueError("Metrics must be a nonempty JSON object")
    encode(metrics)  # Reject non-finite JSON values.
    report = raw["report.md"].decode("utf-8")
    if not report.strip():
        raise ValueError("Expected a nonempty report")
    hashes = {name: digest(content) for name, content in raw.items()}
    audit = None
    if not historical:
        audit = json.loads(read_file(directory, "audit.json"))
        if not isinstance(audit, dict):
            raise ValueError("Expected a JSON audit object")
        if set(audit) != {"verifier", "status", "artifact_sha256"}:
            raise ValueError("Expected verifier, status and artifact_sha256 in the audit")
        if audit["status"] != "PASS" or check_id(audit["verifier"]) == manifest["producer"]:
            raise ValueError("Approval requires a passing attestation from a different verifier")
        if audit["artifact_sha256"] != hashes:
            raise ValueError("Audit hashes do not match the bundle")
    return {
        "manifest": manifest, "metrics": metrics, "report": report, "audit": audit,
        "artifact_sha256": hashes, "evidence_status": "ATTESTED" if audit else "HISTORICAL",
    }

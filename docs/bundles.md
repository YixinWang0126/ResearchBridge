# Experiment bundle

Each experiment directory has `manifest.json`, `metrics.json` and `report.md`. A verified bundle also includes `audit.json`.

- The manifest has a stable `experiment_id` and `topic`, along with `title`, `hypothesis`, `conditions`, `cost_basis`, `decision` and `producer`. IDs use lowercase letters, digits, underscores or hyphens. The decision is `GO`, `NO_GO` or `INCONCLUSIVE`.
- Metrics are a nonempty JSON object. Include units, controls and the measurement basis in the manifest or report.
- The report describes findings and limitations. Each source file is capped at 256 KiB.
- The audit has `status` set to `PASS`, a distinct `verifier` and `artifact_sha256` mapping each of the three source filenames to its SHA-256 hash. Hashes bind the actual bytes.

Use `researchbridge publish PATH` to register a checked bundle or `researchbridge publish PATH --historical` for an old record missing an attestation. Historical records are visibly labeled. Reimporting the same bundle returns the existing digest; a changed bundle requires a new ID. Use the digest returned by `read_experiment` when citing a record in a handoff.

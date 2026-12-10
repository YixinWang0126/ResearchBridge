import runpy
from pathlib import Path


def test_release_check_rejects_private_deployment_values(tmp_path):
    scanner = runpy.run_path(Path(__file__).resolve().parents[1] / "scripts" / "check_public_tree.py")
    (tmp_path / "safe.md").write_text("A public CPU fixture using loopback HTTP at 127.0.0.1.\n")
    (tmp_path / "unsafe.txt").write_text("tun" + "nel_" + "z" * 32)
    (tmp_path / ".env").write_text("DEMO_PLACEHOLDER=1")
    findings = list(scanner["issues"](tmp_path, ["safe.md", "unsafe.txt", ".env"]))
    assert findings == [("unsafe.txt", "tunnel or internal app identifier"), (".env", "private filename")]

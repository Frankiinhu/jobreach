"""Testes de portabilidade multi-OS, scripts/setup.py e acessibilidade."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from database.db import Database
from modules.job_search import decode_csv_bytes
from scripts import setup as setup_script


class PortabilityTests(unittest.TestCase):
    def test_decode_csv_bytes_utf8_bom_and_cp1252(self):
        sample = "cargo,descrição\nEstágio em Análise,São Paulo — ação"
        self.assertEqual(decode_csv_bytes(sample.encode("utf-8-sig")), sample)
        self.assertEqual(decode_csv_bytes(sample.encode("cp1252")), sample)

    def test_export_csv_creates_missing_parent_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            out_path = Path(d) / "nested" / "export" / "opportunities.csv"
            with Database(":memory:") as db:
                count = db.export_csv("opportunities", str(out_path))
            self.assertEqual(count, 0)
            self.assertTrue(out_path.exists())


class SetupScriptTests(unittest.TestCase):
    def test_python_version_check(self):
        self.assertTrue(setup_script.is_python_supported((3, 11)))
        self.assertTrue(setup_script.is_python_supported((3, 13)))
        self.assertFalse(setup_script.is_python_supported((3, 10)))

    def test_venv_python_path_by_os(self):
        root = Path("/tmp/venv")
        self.assertEqual(setup_script.venv_python_path(root, "Windows"), root / "Scripts" / "python.exe")
        self.assertEqual(setup_script.venv_python_path(root, "Linux"), root / "bin" / "python")
        self.assertEqual(setup_script.venv_python_path(root, "Darwin"), root / "bin" / "python")

    def test_copy_missing_templates_is_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / ".env.example").write_text("A=1", encoding="utf-8")
            (base / "profile.example.yaml").write_text("identity: {}", encoding="utf-8")
            (base / "watchlist.example.yaml").write_text("greenhouse: []", encoding="utf-8")
            first = setup_script.copy_missing_templates(base)
            self.assertEqual(set(first), {".env", "profile.yaml", "watchlist.yaml"})
            (base / ".env").write_text("A=custom", encoding="utf-8")
            second = setup_script.copy_missing_templates(base)
            self.assertEqual(second, [])
            self.assertEqual((base / ".env").read_text(encoding="utf-8"), "A=custom")

    def test_install_hints_cover_all_os(self):
        self.assertIn("winget", setup_script.python_install_hint("Windows"))
        self.assertIn("brew", setup_script.python_install_hint("Darwin"))
        self.assertIn("python3-venv", setup_script.python_install_hint("Linux"))


class AccessibilityTests(unittest.TestCase):
    def test_status_text_has_explicit_labels(self):
        fake = mock.MagicMock()
        with mock.patch.dict(sys.modules, {"streamlit": fake}):
            sys.modules.pop("dashboard.common", None)
            from dashboard.common import status_text

            self.assertIn("[OK]", status_text("ok"))
            self.assertIn("[AVISO]", status_text("warn"))
            self.assertIn("[ERRO]", status_text("error"))
            sys.modules.pop("dashboard.common", None)


if __name__ == "__main__":
    unittest.main()

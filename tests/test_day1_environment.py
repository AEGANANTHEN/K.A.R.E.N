"""Day 1 environment, package structure, and configuration verification tests."""

from __future__ import annotations

import importlib
from pathlib import Path
import sys
import tempfile
import unittest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from karen.config import KarenConfig, load_config  # noqa: E402


class TestDay1Environment(unittest.TestCase):
    """Verify Python 3.11 runtime, virtual environment, and Day 1 configuration."""

    def test_python_version_is_3_11(self) -> None:
        self.assertEqual((sys.version_info.major, sys.version_info.minor), (3, 11))

    def test_running_inside_project_venv(self) -> None:
        expected_venv = (PROJECT_ROOT / ".venv").resolve()
        self.assertEqual(Path(sys.prefix).resolve(), expected_venv)

    def test_domain_packages_importable(self) -> None:
        modules = [
            "karen",
            "karen.config",
            "karen.ui",
            "karen.voice",
            "karen.ai",
            "karen.memory",
            "karen.automation",
            "karen.security",
            "karen.documents",
            "karen.productivity",
            "karen.governance",
        ]
        for module_name in modules:
            with self.subTest(module=module_name):
                mod = importlib.import_module(module_name)
                self.assertIsNotNone(mod)

    def test_default_configuration_values(self) -> None:
        cfg = load_config(env_file=PROJECT_ROOT / ".env.nonexistent", environ={})
        self.assertIsInstance(cfg, KarenConfig)
        self.assertEqual(cfg.assistant_name, "KAREN")
        self.assertEqual(cfg.personality, "balanced")
        self.assertEqual(cfg.preferred_voice, "female")
        self.assertEqual(cfg.activation_mode, "both")
        self.assertEqual(cfg.wake_word, "Hey KAREN")
        self.assertEqual(cfg.ai_mode, "auto")
        self.assertEqual(cfg.local_model.provider, "ollama")
        self.assertEqual(cfg.local_model.base_url, "http://localhost:11434")
        self.assertEqual(cfg.database.path, Path("data/karen.db"))
        self.assertEqual(cfg.logging.level, "INFO")

    def test_env_file_and_environ_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "KAREN_AI_MODE=local\nKAREN_LOG_LEVEL=debug\n",
                encoding="utf-8",
            )
            cfg = load_config(
                env_file=env_path,
                environ={"KAREN_AI_MODE": "cloud"},
            )
            self.assertEqual(cfg.ai_mode, "cloud")
            self.assertEqual(cfg.logging.level, "DEBUG")

    def test_invalid_choice_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            load_config(
                env_file=PROJECT_ROOT / ".env.nonexistent",
                environ={"KAREN_AI_MODE": "invalid_mode"},
            )


if __name__ == "__main__":
    unittest.main()

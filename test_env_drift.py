"""Tests for env-drift-detector."""
import unittest
import tempfile
import os
import json
from pathlib import Path
import sys
sys.path.insert(0, "/tmp/env-drift-detector")

from env_drift import (
    parse_env_example,
    scan_python_file,
    scan_js_file,
    scan_directory,
    DriftReport,
)


class TestParseEnvExample(unittest.TestCase):
    def test_basic_parse(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".example", delete=False) as f:
            f.write("DATABASE_URL=\nSECRET_KEY=some_default\n# comment\nAPI_KEY=\n")
            name = f.name
        try:
            result = parse_env_example(name)
            self.assertEqual(result, {"DATABASE_URL", "SECRET_KEY", "API_KEY"})
        finally:
            os.unlink(name)

    def test_ignores_comments(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".example", delete=False) as f:
            f.write("# This is a comment\nFOO=bar\n")
            name = f.name
        try:
            result = parse_env_example(name)
            self.assertEqual(result, {"FOO"})
        finally:
            os.unlink(name)

    def test_missing_file(self):
        result = parse_env_example("/nonexistent/path/.env.example")
        self.assertEqual(result, set())


class TestScanPythonFile(unittest.TestCase):
    def _write_and_scan(self, code: str):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(code)
            name = f.name
        try:
            return scan_python_file(name)
        finally:
            os.unlink(name)

    def test_os_getenv(self):
        usages = self._write_and_scan("import os\nx = os.getenv('DATABASE_URL')\n")
        self.assertEqual(len(usages), 1)
        self.assertEqual(usages[0].var_name, "DATABASE_URL")
        self.assertEqual(usages[0].method, "os.getenv")

    def test_os_environ_get(self):
        usages = self._write_and_scan("import os\nx = os.environ.get('SECRET_KEY', 'default')\n")
        self.assertEqual(len(usages), 1)
        self.assertEqual(usages[0].var_name, "SECRET_KEY")
        self.assertEqual(usages[0].method, "os.environ.get")

    def test_os_environ_subscript(self):
        usages = self._write_and_scan("import os\nx = os.environ['API_KEY']\n")
        self.assertEqual(len(usages), 1)
        self.assertEqual(usages[0].var_name, "API_KEY")

    def test_multiple_vars(self):
        code = ("import os\n"
                "db = os.getenv('DB_HOST')\n"
                "key = os.environ.get('APP_SECRET')\n")
        usages = self._write_and_scan(code)
        names = {u.var_name for u in usages}
        self.assertIn("DB_HOST", names)
        self.assertIn("APP_SECRET", names)

    def test_syntax_error_returns_empty(self):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write("def broken((\n")
            name = f.name
        try:
            result = scan_python_file(name)
            self.assertEqual(result, [])
        finally:
            os.unlink(name)


class TestScanJsFile(unittest.TestCase):
    def _write_and_scan(self, code: str):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".js", delete=False) as f:
            f.write(code)
            name = f.name
        try:
            return scan_js_file(name)
        finally:
            os.unlink(name)

    def test_process_env_dot(self):
        usages = self._write_and_scan("const x = process.env.API_KEY;\n")
        self.assertEqual(len(usages), 1)
        self.assertEqual(usages[0].var_name, "API_KEY")

    def test_process_env_bracket(self):
        usages = self._write_and_scan("const x = process.env['DB_URL'];\n")
        self.assertEqual(len(usages), 1)
        self.assertEqual(usages[0].var_name, "DB_URL")


class TestScanDirectory(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir)

    def _write(self, relpath: str, content: str):
        full = Path(self.tmpdir) / relpath
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content)
        return full

    def test_undocumented_detection(self):
        self._write(".env.example", "DATABASE_URL=\n")
        self._write("app.py", "import os\ndb = os.getenv('DATABASE_URL')\nkey = os.getenv('SECRET_KEY')\n")
        report = scan_directory(Path(self.tmpdir))
        self.assertIn("SECRET_KEY", report.undocumented)
        self.assertNotIn("DATABASE_URL", report.undocumented)

    def test_dead_config_detection(self):
        self._write(".env.example", "DATABASE_URL=\nUNUSED_VAR=\n")
        self._write("app.py", "import os\ndb = os.getenv('DATABASE_URL')\n")
        report = scan_directory(Path(self.tmpdir))
        self.assertIn("UNUSED_VAR", report.dead_config)
        self.assertNotIn("DATABASE_URL", report.dead_config)

    def test_well_documented(self):
        self._write(".env.example", "API_KEY=\n")
        self._write("app.py", "import os\nkey = os.getenv('API_KEY')\n")
        report = scan_directory(Path(self.tmpdir))
        self.assertIn("API_KEY", report.well_documented)
        self.assertEqual(len(report.undocumented), 0)
        self.assertEqual(len(report.dead_config), 0)

    def test_no_env_example(self):
        self._write("app.py", "import os\ndb = os.getenv('DB_URL')\n")
        report = scan_directory(Path(self.tmpdir))
        self.assertIn("DB_URL", report.undocumented)
        self.assertEqual(len(report.example_vars), 0)

    def test_skips_node_modules(self):
        self._write(".env.example", "")
        self._write("node_modules/lib/index.js", "const x = process.env.SECRET;\n")
        report = scan_directory(Path(self.tmpdir))
        self.assertNotIn("SECRET", report.code_vars)

    def test_js_files_scanned(self):
        self._write(".env.example", "NEXT_PUBLIC_API_URL=\n")
        self._write("frontend/config.js", "const url = process.env.NEXT_PUBLIC_API_URL;\n")
        self._write("frontend/missing.js", "const key = process.env.STRIPE_KEY;\n")
        report = scan_directory(Path(self.tmpdir))
        self.assertIn("NEXT_PUBLIC_API_URL", report.well_documented)
        self.assertIn("STRIPE_KEY", report.undocumented)


class TestCLI(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir)

    def _write(self, relpath: str, content: str):
        full = Path(self.tmpdir) / relpath
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content)

    def test_json_output(self):
        from env_drift import main
        import io
        from contextlib import redirect_stdout
        self._write(".env.example", "DB_URL=\n")
        self._write("app.py", "import os\ndb = os.getenv('DB_URL')\nhidden = os.getenv('SECRET')\n")
        buf = io.StringIO()
        with redirect_stdout(buf):
            main([self.tmpdir, "--json"])
        data = json.loads(buf.getvalue())
        self.assertIn("SECRET", data["undocumented"])
        self.assertIn("DB_URL", data["well_documented"])

    def test_fail_on_drift_exit_code(self):
        from env_drift import main
        self._write(".env.example", "")
        self._write("app.py", "import os\nkey = os.getenv('MISSING_VAR')\n")
        with self.assertRaises(SystemExit) as cm:
            main([self.tmpdir, "--fail-on-drift"])
        self.assertEqual(cm.exception.code, 1)


if __name__ == "__main__":
    unittest.main()

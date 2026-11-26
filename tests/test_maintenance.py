"""Safety tests for legacy and managed backup maintenance (no Docker required)."""
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
ENGINE = json.loads((ROOT / "versions.json").read_text())["engine"]
SPEC = importlib.util.spec_from_file_location("maintenance", ROOT / ENGINE / "maintenance/_sourced/maintenance.py")
maintenance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(maintenance)

class MaintenanceTests(unittest.TestCase):
    def test_quoting_and_validation(self):
        self.assertEqual(maintenance.quote_identifier("a`b"), "`a``b`")
        with mock.patch.dict(os.environ, {f"{ENGINE.upper()}_DATABASE":"a\nDROP"}, clear=True):
            with self.assertRaises(maintenance.MaintenanceError):
                maintenance.required_database(ENGINE)

    def test_filename_escape_refused_without_database_connection(self):
        with tempfile.TemporaryDirectory() as d:
            env = {f"{ENGINE.upper()}_DATABASE":"sample", "BACKUP_DIR":d}
            with mock.patch.dict(os.environ, env, clear=True):
                with self.assertRaises(maintenance.MaintenanceError):
                    maintenance.restore(ENGINE, "../other.sql.gz", yes=True, confirm_db="sample",
                                        legacy=False, legacy_confirm_db=None)

    def test_retention_dry_run_does_not_delete_unrelated_files(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            (folder / "unrelated-file.txt").write_text("keep me")
            (folder / "backup_symlink.sql.gz").symlink_to(folder / "unrelated-file.txt")
            with mock.patch.dict(os.environ, {f"{ENGINE.upper()}_DATABASE":"sample", "BACKUP_DIR":d}, clear=True):
                maintenance.retention(ENGINE, keep=1, yes=False)
                self.assertEqual((folder / "unrelated-file.txt").read_text(), "keep me")
                self.assertTrue((folder / "backup_symlink.sql.gz").is_symlink())

    def test_cannot_keep_zero(self):
        with self.assertRaises(maintenance.MaintenanceError):
            maintenance.retention(ENGINE, keep=0, yes=True)

    def test_unmanifested_backup_requires_opt_in(self):
        with tempfile.TemporaryDirectory() as d:
            import gzip
            with gzip.open(Path(d) / "backup_old.sql.gz", "wb") as f:
                f.write(b"-- historical SQL")
            with mock.patch.dict(os.environ, {f"{ENGINE.upper()}_DATABASE":"sample", "BACKUP_DIR":d}, clear=True):
                with mock.patch.object(maintenance, "client_options") as auth:
                    auth.return_value.__enter__.return_value="TEST"
                    with self.assertRaisesRegex(maintenance.MaintenanceError, "Unmanifested"):
                        maintenance.restore(ENGINE, "backup_old.sql.gz", yes=True,
                                            confirm_db="sample", legacy=False, legacy_confirm_db=None)

    def test_corrupt_manifest_must_fail_before_dropping_database(self):
        with tempfile.TemporaryDirectory() as d:
            import gzip
            archive = Path(d) / "backup_demo.sql.gz"
            with gzip.open(archive, "wb") as f:
                f.write(b"SQL")
            metadata = {
                "format": "fifoa-legacy-managed-v1", "engine": ENGINE,
                "database": "sample", "archive": archive.name, "major": "8",
                "size": archive.stat().st_size, "sha256": "0"*64,
            }
            Path(str(archive)+".json").write_text(json.dumps(metadata))
            with mock.patch.dict(os.environ, {f"{ENGINE.upper()}_DATABASE":"sample", "BACKUP_DIR":d}, clear=True):
                with mock.patch.object(maintenance, "query") as query:
                    with mock.patch.object(maintenance, "client_options") as auth:
                        auth.return_value.__enter__.return_value="TEST"
                        with self.assertRaisesRegex(maintenance.MaintenanceError, "checksum"):
                            maintenance.restore(ENGINE, archive.name, yes=True,
                                                confirm_db="sample", legacy=False, legacy_confirm_db=None)
                        query.assert_not_called()

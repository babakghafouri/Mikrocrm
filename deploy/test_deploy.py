"""Exercise the deployment entry point with real Git and isolated service doubles."""
import gzip
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("aaPanel-deploy.sh").resolve()


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.origin = self.root / "origin"
        self.app = self.root / "app"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "commands"
        self.git("init", "--initial-branch=main", str(self.origin), cwd=self.root)
        (self.origin / "version").write_text("old")
        (self.origin / ".gitignore").write_text("/backups/\n")
        self.git("add", ".", cwd=self.origin)
        self.git("commit", "-m", "old", cwd=self.origin)
        self.old = self.git("rev-parse", "HEAD", cwd=self.origin)
        self.git("clone", str(self.origin), str(self.app), cwd=self.root)
        (self.origin / "version").write_text("new")
        self.git("commit", "-am", "new", cwd=self.origin)
        self.new = self.git("rev-parse", "HEAD", cwd=self.origin)
        self.stub("docker", '''printf '%s\n' "$*" >> "$COMMANDS"
case "$2" in
  exec) printf '%s\n' 'CREATE TABLE synthetic (code text);'
        [[ "${CASE:-}" != dump-fail ]] ;;
  build) [[ "${CASE:-}" != build-fail ]] ;;
  *) exit 0 ;;
esac''')
        self.stub("curl", '''[[ "${CASE:-}" != health-fail || "$(cat version)" == old ]]''')
        self.stub("sleep", "exit 0")

    def git(self, *args, cwd=None):
        return subprocess.check_output(
            ["git", "-c", "user.name=CI", "-c", "user.email=ci@example.invalid", *args],
            cwd=cwd or self.app, text=True, stderr=subprocess.PIPE,
        ).strip()

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\n" + body + "\n")
        path.chmod(0o700)

    def deploy(self, case="", sha=None):
        return subprocess.run(
            ["bash", str(SCRIPT), sha or self.new],
            env={**os.environ, "APP_DIR": str(self.app), "COMMANDS": str(self.log),
                 "CASE": case, "PATH": f"{self.bin}:{os.environ['PATH']}"},
            text=True, capture_output=True, timeout=20,
        )

    def assert_backup(self):
        backup, = list((self.app / "backups").glob("*"))
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o600)
        self.assertIn(b"CREATE TABLE synthetic", gzip.decompress(backup.read_bytes()))

    def test_rolls_out_verified_sha_and_keeps_database_container(self):
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.new)
        self.assert_backup()
        self.assertIn("compose up -d --no-deps backend frontend", self.log.read_text())
        self.assertNotIn("--remove-orphans", self.log.read_text())

    def test_rejects_changed_remote_main_before_backup_or_rollout(self):
        result = self.deploy(sha=self.old)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Remote main changed", result.stderr)
        self.assertFalse(self.log.exists())

    def test_backup_failure_leaves_checkout_and_containers_unchanged(self):
        result = self.deploy(case="dump-fail")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.old)
        self.assertEqual(list((self.app / "backups").glob("*")), [])
        self.assertNotIn("compose up", self.log.read_text())

    def test_build_failure_does_not_restart_containers(self):
        result = self.deploy(case="build-fail")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.old)
        self.assert_backup()
        self.assertNotIn("compose up", self.log.read_text())

    def test_failed_health_check_verifies_old_app_after_rollback(self):
        result = self.deploy(case="health-fail")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Application rollback is ready", result.stderr)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.old)
        self.assert_backup()
        self.assertEqual(self.log.read_text().count("compose up"), 2)

    def test_same_commit_checks_health_without_restarting(self):
        self.git("pull", "--ff-only", "origin", "main")
        result = self.deploy()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Already installed and ready", result.stdout)
        self.assertNotIn("compose up", self.log.read_text())


if __name__ == "__main__":
    unittest.main()

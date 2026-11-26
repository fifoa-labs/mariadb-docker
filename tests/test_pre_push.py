"""Exercise branch checks using disposable real Git repositories."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

TOOL=Path(__file__).resolve().parents[1]/"tools/pre_push.py"

def run(args,cwd):
    return subprocess.run(args,cwd=cwd,capture_output=True,text=True,check=False)

class PrePushChecks(unittest.TestCase):
    def test_main_is_refused_and_feature_is_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run(["git","init","-b","main"],d).returncode,0)
            self.assertEqual(run(["git","config","user.name","Test"],d).returncode,0)
            self.assertEqual(run(["git","config","user.email","test@example.com"],d).returncode,0)
            (Path(d)/"README").write_text("base\n")
            self.assertEqual(run(["git","add","README"],d).returncode,0)
            self.assertEqual(run(["git","commit","-m","base"],d).returncode,0)
            self.assertNotEqual(run([sys.executable,str(TOOL)],d).returncode,0)
            self.assertEqual(run(["git","branch","feature/test"],d).returncode,0)
            self.assertEqual(run(["git","update-ref","refs/remotes/origin/main","HEAD"],d).returncode,0)
            self.assertEqual(run(["git","switch","feature/test"],d).returncode,0)
            self.assertEqual(run([sys.executable,str(TOOL)],d).returncode,0)

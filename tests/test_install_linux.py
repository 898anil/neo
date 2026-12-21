"""deploy/install-linux.sh: the service account gets ~/.neo itself, not only the logs folder inside it."""

import getpass
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "install-linux.sh"


@unittest.skipUnless(sys.platform == "linux", "the installer is for Linux")
class NeoFolderTest(unittest.TestCase):
    """Runs the installer's own command as this user. Without root the owner can't differ, but the mode shows the
    same thing: install -d sets both only on the folders it is given, and leaves a parent it creates at 755."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.neo = self.home / ".neo"

    def install(self):
        command = next(line for line in SCRIPT.read_text().splitlines()
                       if line.startswith("install -d") and '"$LOG_DIR"' in line)
        subprocess.run(["bash", "-euc", f"umask 022; {command}"], check=True,
                       env={"PATH": "/usr/bin:/bin", "SVC_USER": getpass.getuser(), "SVC_HOME": str(self.home),
                            "LOG_DIR": str(self.neo / "logs")})

    def mode(self, path):
        return oct(path.stat().st_mode & 0o777)

    def test_fresh_install_sets_up_the_neo_folder(self):
        self.install()
        self.assertEqual(self.mode(self.neo), "0o700")
        self.assertEqual(self.mode(self.neo / "logs"), "0o700")

    def test_running_it_again_repairs_the_folder_and_keeps_memory(self):
        self.neo.mkdir()
        self.neo.chmod(0o755)
        (self.neo / "memory").mkdir()
        (self.neo / "memory" / "me.md").write_text("- open a draft PR\n")
        self.install()
        self.assertEqual(self.mode(self.neo), "0o700")
        self.assertEqual((self.neo / "memory" / "me.md").read_text(), "- open a draft PR\n")


if __name__ == "__main__":
    unittest.main()

"""Start the real backend and interface on a throwaway home folder, for the browser tests."""

import os
import shutil
import sys
from pathlib import Path

from scripts import dev
from tests.benchmark.tasks import build_world

world = Path(sys.argv[1])
shutil.rmtree(world, ignore_errors=True)
home = world / "Nikhil"
build_world(home)
(home / "Desktop").mkdir()
os.environ |= {"HOME": str(home), "USERPROFILE": str(home), "PYTHON_KEYRING_BACKEND": "keyring.backends.fail.Keyring"}
sys.argv = ["dev", "--data", str(world / "data")]
raise SystemExit(dev.main())

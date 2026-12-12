"""Format check, lint and tests. Used by ./dev check and by the stop hook."""

import subprocess
import sys

for args in (["ruff", "format", "--check", "."], ["ruff", "check", "."], ["pytest", "-q"]):
    if code := subprocess.run([sys.executable, "-m", *args]).returncode:
        sys.exit(code)

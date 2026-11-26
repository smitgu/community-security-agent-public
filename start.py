"""Start Orrery: python start.py   (python start.py --help explains what it does; --check changes nothing).

This file only checks the Python version, in syntax any Python can read, and then runs
app/launcher/start.py, which does the work.
"""
import os
import platform
import sys

if sys.version_info < (3, 13):
    system = platform.system()
    if system == "Windows":
        how = ("Install Python 3.13 or newer from https://www.python.org/downloads/ (or: winget install "
               "Python.Python.3.13), open a new terminal and run: py -3.13 start.py")
    elif system == "Darwin":
        how = "Install it with: brew install python@3.13 (or from https://www.python.org/downloads/), then run: python3.13 start.py"
    else:
        how = ("Install Python 3.13, for example with uv (https://docs.astral.sh/uv/): "
               "uv python install 3.13, then run: uv run --python 3.13 start.py")
    sys.stderr.write("Orrery needs Python 3.13 or newer; this is Python %d.%d.\n%s\n" % (sys.version_info[0],
                                                                                       sys.version_info[1], how))
    sys.exit(1)

import runpy  # noqa: E402

runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app", "launcher", "start.py"), run_name="__main__")

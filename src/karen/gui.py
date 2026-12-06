"""Entry point for the packaged KAREN.exe (PyInstaller) and ``python -m karen.gui``."""

import sys

from karen.ui.__main__ import main

if __name__ == "__main__":
    sys.exit(main())

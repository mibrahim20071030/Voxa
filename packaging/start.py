"""What Voxa.exe runs. PyInstaller also searches the folder of this file, and in voxa/ it would take voxa/types.py for
Python's own `types`. So it cannot be voxa/__main__.py."""
import sys

from voxa.app import main

sys.exit(main())

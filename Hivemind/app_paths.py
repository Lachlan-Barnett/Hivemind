import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).parent
    SOURCE = APP_DIR / "hivemind"
    for folder in (SOURCE / "dist" / "Hivemind", SOURCE):   # the exe sits in the main folder, its data in the first of these (a fresh download has no dist)
        if folder.is_dir():
            APP_DIR = folder
            break
else:
    APP_DIR = Path(__file__).parent

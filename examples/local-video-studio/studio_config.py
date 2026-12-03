"""Operator-configurable paths. Runtime data must stay outside this checkout."""
import os
from pathlib import Path
ROOT = Path(os.environ.get('VIDEO_STUDIO_ROOT', 'D:/video-studio'))
DATA = Path(os.environ.get('SUPERCLAW_DATA', 'D:/SuperClaw/data'))
WORKSPACE = Path(os.environ.get('SUPERCLAW_WORKSPACE', 'D:/SuperClaw/projects'))
KOKORO = Path(os.environ.get('KOKORO_ROOT', str(DATA / 'kokoro')))

import os
import sys
import tempfile
import types
from pathlib import Path

# The bot keeps its data under the working directory, so run the tests in a throwaway one.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.chdir(tempfile.mkdtemp())

# Importing the real module loads a Whisper model.
sys.modules["transcribe"] = types.SimpleNamespace(transcribe_voice=lambda path: "spoken words")

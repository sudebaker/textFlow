import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import pyannote.audio  # noqa: F401
except ImportError:
    pyannote = ModuleType("pyannote")
    pyannote.audio = ModuleType("pyannote.audio")
    pyannote.audio.Pipeline = MagicMock()
    sys.modules.update({"pyannote": pyannote, "pyannote.audio": pyannote.audio})

try:
    import torch  # noqa: F401
except ImportError:
    torch = ModuleType("torch")
    torch.from_numpy = MagicMock()
    torch.device = MagicMock()
    sys.modules["torch"] = torch

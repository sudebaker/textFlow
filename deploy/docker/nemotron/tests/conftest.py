import contextlib
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import transformers  # noqa: F401
except ImportError:
    transformers = ModuleType("transformers")
    transformers.AutoProcessor = MagicMock()
    transformers.AutoModelForAudioFrameClassification = MagicMock()
    sys.modules["transformers"] = transformers

try:
    import torch  # noqa: F401
except ImportError:
    torch = ModuleType("torch")
    torch.inference_mode = contextlib.nullcontext
    sys.modules["torch"] = torch

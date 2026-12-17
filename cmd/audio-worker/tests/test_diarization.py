import pytest
from diarization import DiarizationFlow

from pkg.audio_client.models import DiarizationResult


class FakeDiarizer:
    def __init__(self, name):
        self.name = name
        self.calls = []

    def diarize(self, audio_bytes, filename, num_speakers=None):
        self.calls.append(num_speakers)
        return DiarizationResult(turns=[], model=self.name)


@pytest.mark.parametrize(
    "num_speakers, engine", [(None, "nemotron"), (2, "nemotron"), (8, "nemotron"), (9, "pyannote")]
)
def test_engine_depends_on_the_expected_number_of_speakers(num_speakers, engine):
    flow = DiarizationFlow(nemotron=FakeDiarizer("nemotron"), pyannote=FakeDiarizer("pyannote"))

    assert flow.engine_for(num_speakers) == engine


def test_only_pyannote_receives_the_number_of_speakers():
    nemotron, pyannote = FakeDiarizer("nemotron"), FakeDiarizer("pyannote")
    flow = DiarizationFlow(nemotron=nemotron, pyannote=pyannote)

    assert flow.diarize(b"audio", "a.wav", num_speakers=4).model == "nemotron"
    assert flow.diarize(b"audio", "a.wav", num_speakers=12).model == "pyannote"
    assert nemotron.calls == [None]
    assert pyannote.calls == [12]


@pytest.mark.parametrize(
    "deployed, num_speakers, missing",
    [
        ({"pyannote": FakeDiarizer("pyannote")}, None, "nemotron"),
        ({"nemotron": FakeDiarizer("nemotron")}, 12, "pyannote"),
        ({}, 3, "nemotron"),
    ],
)
def test_a_diarizer_that_is_not_deployed_fails(deployed, num_speakers, missing):
    flow = DiarizationFlow(**deployed)

    with pytest.raises(RuntimeError, match=f"needs {missing}, which is not deployed"):
        flow.diarize(b"audio", "a.wav", num_speakers=num_speakers)

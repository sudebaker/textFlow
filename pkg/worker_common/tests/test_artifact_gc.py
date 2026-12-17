"""Every Redis key that points to the artifact store must keep its artifact alive."""

from fnmatch import fnmatchcase

from pkg.worker_common.artifact_gc import collect_live_refs


class FakePipeline:
    def __init__(self, values):
        self.values = values
        self.keys = []

    def get(self, key):
        self.keys.append(key)

    def execute(self):
        return [self.values[key] for key in self.keys]


class FakeRedis:
    def __init__(self, values):
        self.values = values

    def scan(self, cursor, match, count):
        return 0, [key for key in self.values if fnmatchcase(key, match)]

    def pipeline(self):
        return FakePipeline(self.values)


def test_audio_job_refs_are_live():
    """Test the text, chunks and segments of an audio job keep their artifacts."""
    digests = {"text": "1" * 64, "chunks": "2" * 64, "audio_segments": "3" * 64}
    redis_client = FakeRedis({f"orchestrator:job:job-1:{suffix}": f"sha256:{d}" for suffix, d in digests.items()})

    assert collect_live_refs(redis_client) == set(digests.values())

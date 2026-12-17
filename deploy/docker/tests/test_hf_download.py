"""Descarga HF (modo --only): revisión fijada y descarga directa a dir plano.

huggingface_hub se sustituye por un módulo falso que registra las llamadas.
"""
import sys
from pathlib import Path
from types import ModuleType

import pytest

import download_models as dm


@pytest.fixture()
def hub(tmp_path, monkeypatch):
    calls = []

    def snapshot_download(repo, revision=None, cache_dir=None, local_dir=None, allow_patterns=None):
        calls.append(
            {
                "repo": repo,
                "revision": revision,
                "cache_dir": cache_dir,
                "local_dir": local_dir,
                "allow_patterns": allow_patterns,
            }
        )
        target = Path(local_dir) if local_dir else Path(cache_dir) / "snap"
        job = next(job for job in dm.HF_JOBS.values() if job["repo"] == repo)
        for name in job["required"]:
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            (target / name).write_text("x")
        return str(target)

    fake = ModuleType("huggingface_hub")
    fake.snapshot_download = snapshot_download
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake)
    monkeypatch.setattr(dm, "STAGING_DIR", tmp_path)
    monkeypatch.setattr(dm, "HF_CACHE_DIR", tmp_path / "huggingface_cache")
    return calls


def test_qwen_jobs_download_pinned_revision_into_flat_dirs(hub, tmp_path):
    assert dm.run_hf_jobs(["qwen-asr", "qwen-forcedaligner"])

    assert hub == [
        {
            "repo": "Qwen/Qwen3-ASR-1.7B",
            "revision": "7278e1e70fe206f11671096ffdd38061171dd6e5",
            "cache_dir": None,
            "local_dir": tmp_path / "qwen3-asr-1.7b",
            "allow_patterns": None,
        },
        {
            "repo": "Qwen/Qwen3-ForcedAligner-0.6B",
            "revision": "c7cbfc2048c462b0d63a45797104fc9db3ad62b7",
            "cache_dir": None,
            "local_dir": tmp_path / "qwen3-forcedaligner-0.6b",
            "allow_patterns": None,
        },
    ]
    assert (tmp_path / "qwen3-asr-1.7b" / "model-00001-of-00002.safetensors").is_file()
    assert not (tmp_path / "huggingface_cache").exists()


def test_flat_dir_already_complete_is_not_downloaded_again(hub):
    dm.run_hf_jobs(["qwen-asr"])
    dm.run_hf_jobs(["qwen-asr"])

    assert len(hub) == 1


def test_jobs_without_local_dir_keep_the_hf_cache(hub, tmp_path):
    assert dm.run_hf_jobs(["whisper"])

    assert hub == [
        {
            "repo": dm.WHISPER_REPO,
            "revision": None,
            "cache_dir": tmp_path / "huggingface_cache" / "hub",
            "local_dir": None,
            "allow_patterns": None,
        }
    ]


def test_diarization_jobs_download_only_the_files_they_need(hub, tmp_path, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "token")

    assert dm.run_hf_jobs(["nemotron", "pyannote"])

    assert hub == [
        {
            "repo": "nvidia/Nemotron-3-Diarization",
            "revision": "52a432672732425e4c19765b9fec9b5810e6f4ba",
            "cache_dir": None,
            "local_dir": tmp_path / "nemotron-3-diarization",
            "allow_patterns": ["config.json", "model.safetensors", "processor_config.json"],
        },
        {
            "repo": "pyannote/speaker-diarization-community-1",
            "revision": "3533c8cf8e369892e6b79ff1bf80f7b0286a54ee",
            "cache_dir": None,
            "local_dir": tmp_path / "pyannote-community-1",
            "allow_patterns": dm.HF_JOBS["pyannote"]["required"],
        },
    ]
    assert (tmp_path / "pyannote-community-1" / "plda" / "plda.npz").is_file()


def test_gated_job_without_token_fails_before_downloading(hub, monkeypatch, capsys):
    monkeypatch.delenv("HF_TOKEN", raising=False)

    assert not dm.run_hf_jobs(["pyannote"])

    assert hub == []
    assert "HF_TOKEN" in capsys.readouterr().out


def test_gated_job_already_in_staging_needs_no_token(hub, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "token")
    dm.run_hf_jobs(["pyannote"])
    monkeypatch.delenv("HF_TOKEN")

    assert dm.run_hf_jobs(["pyannote"])
    assert len(hub) == 1


def test_container_gets_the_token_name_but_not_its_value(tmp_path, monkeypatch):
    monkeypatch.setenv("HF_TOKEN", "secret-token")
    monkeypatch.setattr(dm, "STAGING_DIR", tmp_path)
    commands = []
    monkeypatch.setattr(dm.subprocess, "call", lambda cmd: commands.append(cmd) or 0)

    assert dm.dispatch_hf_in_container(["pyannote"])

    command = commands[0]
    assert command[command.index("HF_TOKEN") - 1] == "-e"
    assert not any("secret-token" in part for part in command)

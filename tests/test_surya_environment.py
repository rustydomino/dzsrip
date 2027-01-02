import json
import os
import subprocess
import sys
import venv
from pathlib import Path
from types import SimpleNamespace

import pytest

from dzsrip.analysis.surya_environment import (
    SuryaSetupError, detect_surya_version, resolve_surya_executable,
)
from dzsrip.analysis import surya_environment as environment


def _script(path, header=None):
    path.write_text((header or f"#!{sys.executable}") + "\nraise SystemExit(99)\n")
    path.chmod(0o755)
    return path


def test_resolution_priority_and_no_fallback_from_invalid_selection(tmp_path, monkeypatch):
    on_path = _script(tmp_path / "surya_ocr")
    explicit = _script(tmp_path / "explicit surya")
    via_env = _script(tmp_path / "env surya")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("DZSRIP_SURYA_EXECUTABLE", raising=False)
    assert resolve_surya_executable() == on_path
    monkeypatch.setenv("DZSRIP_SURYA_EXECUTABLE", str(via_env))
    assert resolve_surya_executable() == via_env
    assert resolve_surya_executable(explicit) == explicit
    with pytest.raises(SuryaSetupError):
        resolve_surya_executable(tmp_path / "missing")
    monkeypatch.setenv("DZSRIP_SURYA_EXECUTABLE", "")
    with pytest.raises(SuryaSetupError):
        resolve_surya_executable()
    assert resolve_surya_executable(explicit) == explicit


def test_resolution_relative_paths_tilde_and_permissions(tmp_path, monkeypatch):
    program = _script(tmp_path / "surya test")
    monkeypatch.chdir(tmp_path)
    assert resolve_surya_executable("./surya test") == program
    expanduser = environment.os.path.expanduser
    monkeypatch.setattr(environment.os.path, "expanduser", lambda value: str(program) if value == "~/surya test" else expanduser(value))
    assert resolve_surya_executable("~/surya test") == program
    program.chmod(0o644)
    with pytest.raises(SuryaSetupError, match="not executable"):
        resolve_surya_executable(program)
    with pytest.raises(SuryaSetupError):
        resolve_surya_executable(tmp_path)


def test_version_comes_from_real_separate_interpreter_metadata_without_surya(tmp_path):
    # Only standard-library venv + synthetic dist-info; no Surya code, pip, GPU or downloads.
    root = tmp_path / "selected-env"
    venv.EnvBuilder(with_pip=False).create(root)
    python = root / "bin" / "python"
    purelib = Path(subprocess.check_output(
        [str(python), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True,
    ).strip())
    metadata = purelib / "surya_ocr-9.8.7.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: surya-ocr\nVersion: 9.8.7\n")
    executable = _script(root / "bin" / "surya_ocr", f"#!{python}")
    # Running this script itself would exit 99: detection must query only its Python metadata.
    assert detect_surya_version(executable) == "9.8.7"


@pytest.mark.parametrize("header", ["#!/selected/env/bin/python", "#!/usr/bin/env python3", "#!/usr/bin/env -S python3 -I"])
def test_probe_arguments_preserve_environment_symlink_and_avoid_version_flag(tmp_path, monkeypatch, header):
    executable = _script(tmp_path / "surya_ocr", header)
    calls = []
    monkeypatch.setattr(environment.shutil, "which", lambda name: "/selected/env/bin/python3")
    def probe(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps({"version": "3.2.1"}), stderr="")
    monkeypatch.setattr(environment.subprocess, "run", probe)
    assert detect_surya_version(executable) == "3.2.1"
    argv, options = calls[0]
    assert argv[0].startswith("/selected/env/bin/python")
    assert "--version" not in argv and "surya_ocr" not in argv
    assert "importlib.metadata" in argv[-1] and 'm.version("surya-ocr")' in argv[-1]
    assert options["timeout"] == 10 and options["capture_output"] is True


@pytest.mark.parametrize("header", [
    "#!/bin/sh", "no shebang", "#!/usr/bin/env", "#!/usr/bin/env python3 -I",
    "#!relative/python", "#!python", "#!/usr/bin/env -u TEST python3",
])
def test_unreliable_interpreter_association_is_rejected(tmp_path, header):
    with pytest.raises(SuryaSetupError, match="Cannot detect"):
        detect_surya_version(_script(tmp_path / "surya_ocr", header))


@pytest.mark.parametrize("response", [
    SimpleNamespace(returncode=1, stdout="", stderr="package absent"),
    SimpleNamespace(returncode=0, stdout="not-json", stderr=""),
    SimpleNamespace(returncode=0, stdout='{"version": null}', stderr=""),
    SimpleNamespace(returncode=0, stdout='{"version": ""}', stderr=""),
])
def test_version_failure_never_invents_a_default(tmp_path, monkeypatch, response):
    executable = _script(tmp_path / "surya_ocr")
    monkeypatch.setattr(environment.subprocess, "run", lambda *a, **k: response)
    with pytest.raises(SuryaSetupError):
        detect_surya_version(executable)


def test_version_timeout_is_clear(tmp_path, monkeypatch):
    executable = _script(tmp_path / "surya_ocr")
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("metadata probe", 10)
    monkeypatch.setattr(environment.subprocess, "run", timeout)
    with pytest.raises(SuryaSetupError, match="timed out"):
        detect_surya_version(executable)

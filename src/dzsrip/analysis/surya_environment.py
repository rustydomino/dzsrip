"""Executable resolution and version provenance for Surya's Python console script."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path


class SuryaSetupError(ValueError):
    pass


def resolve_surya_executable(explicit: str | Path | None = None) -> Path:
    configured = explicit if explicit is not None else os.environ.get("DZSRIP_SURYA_EXECUTABLE")
    if configured is None:
        configured = "surya_ocr"
    try:
        value = os.fspath(configured)
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError("empty or invalid executable")
        expanded = os.path.expanduser(value)
        if isinstance(configured, Path) or os.sep in expanded:
            candidate = Path(expanded).absolute()
        else:
            found = shutil.which(expanded)
            if not found:
                raise ValueError("executable not found on PATH")
            candidate = Path(found).absolute()
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            raise ValueError("executable is missing, not a regular file or not executable")
        return candidate
    except (OSError, TypeError, ValueError) as error:
        raise SuryaSetupError(
            "Cannot use selected Surya executable; provide --surya-executable, "
            f"DZSRIP_SURYA_EXECUTABLE or surya_ocr on PATH: {error}"
        ) from error


def detect_surya_version(executable: str | Path) -> str:
    """Query metadata using the selected console script's Python, never dzsrip's.

    Direct Python shebangs and simple env/env -S Python shebangs are supported.
    Arbitrary shell/binary wrappers fail rather than guessing an interpreter.
    Preserve venv interpreter symlinks: resolving bin/python would lose its venv.
    """
    try:
        with Path(executable).open("rb") as stream:
            header = stream.readline(4096).decode("utf-8").rstrip("\r\n")
        if not header.startswith("#!"):
            raise ValueError("selected executable is not a Python console script")
        parts = header[2:].strip().split(maxsplit=1)
        if not parts:
            raise ValueError("missing console-script interpreter")
        interpreter, arguments = parts[0], parts[1:]
        if Path(interpreter).name == "env":
            tokens = shlex.split(arguments[0]) if arguments else []
            if tokens[:1] == ["-S"]:
                tokens = tokens[1:]
            elif len(tokens) != 1:
                raise ValueError("unsupported env shebang; cannot associate a Python environment")
            if not tokens or tokens[0].startswith("-"):
                raise ValueError("missing env Python interpreter")
            interpreter = shutil.which(tokens[0]) or ""
            arguments = tokens[1:]
        if not re.fullmatch(r"python(?:[0-9]+(?:\.[0-9]+)*)?", Path(interpreter).name):
            raise ValueError("console-script interpreter is not a supported Python executable")
        if not Path(interpreter).is_absolute() or any(arg in ("-c", "-m") for arg in arguments):
            raise ValueError("cannot reliably identify the console-script Python environment")
        probe = subprocess.run(
            [interpreter, *arguments, "-I", "-c",
             'import importlib.metadata as m, json; print(json.dumps({"version": m.version("surya-ocr")}))'],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=False,
        )
        if probe.returncode != 0:
            raise ValueError(f"selected Python metadata query failed: {probe.stderr[-1000:]}")
        data = json.loads(probe.stdout)
        version = data.get("version") if type(data) is dict else None
        if not isinstance(version, str) or not version.strip():
            raise ValueError("surya-ocr distribution version is missing")
        version.encode("utf-8")
        return version
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise SuryaSetupError(f"Cannot detect surya-ocr version from selected executable: {error}") from error

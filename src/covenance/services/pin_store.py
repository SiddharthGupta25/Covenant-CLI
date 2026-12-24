"""Store pins under `.covenance/pins/<name>/` (VL-60, VL-61). Pins are local only.

A pin is built in a temporary folder and renamed into place, so a failed or
interrupted save leaves no pin behind, and an existing pin is never written to.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from covenance.core.exit_codes import UsageError
from covenance.core.located_error import ConfigError, LocatedError
from covenance.core.pin import PIN_VERSION, Pin, PinName
from covenance.core.validation import validate_model
from covenance.core.yaml_loader import load_yaml_file
from covenance.services.init_templates import STATE_DIR
from covenance.services.trial_store import write_yaml

PINS_DIR = "pins"
PIN_FILE = "pin.yaml"
_NAME = TypeAdapter(PinName)


def pins_dir(project_dir: Path) -> Path:
    """The folder holding one folder per pin."""
    return project_dir / STATE_DIR / PINS_DIR


def pin_dir(project_dir: Path, name: str) -> Path:
    """The folder of the pin `name`. Raises `UsageError` (exit 3) for an unusable name."""
    try:
        _NAME.validate_python(name)
    except ValidationError as exc:
        raise UsageError(
            f"Pin name {name!r} is not usable. Use lowercase letters, digits and hyphens, "
            "starting with a letter or digit, and not a Windows device name such as `con`."
        ) from exc
    return pins_dir(project_dir) / name


def _exists(name: str) -> UsageError:
    return UsageError(f"Pin {name!r} already exists. Pins cannot be changed; use another name.")


def save_pin(project_dir: Path, pin: Pin, run_directory: Path) -> Path:
    """Write `pin` with the traces and verdicts of its case runs, and return its folder.

    The files are copied from `run_directory` as they are (already redacted).
    Raises `UsageError` (exit 3) if the name is taken and `ConfigError` (exit 3)
    if a file of the run cannot be copied.
    """
    target = pin_dir(project_dir, pin.name)
    if target.exists():
        raise _exists(pin.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    # The leading dot keeps the folder from ever being a pin name.
    staging = Path(tempfile.mkdtemp(prefix=".tmp-", dir=target.parent))
    try:
        for case_run in pin.case_runs:
            for name in (f"{case_run}.yaml", f"{case_run}.verdicts.yaml"):
                _copy(run_directory / name, staging / name)
        write_yaml(staging / PIN_FILE, pin.model_dump(mode="json"))
        try:
            staging.rename(target)
        except OSError as exc:
            if target.exists():  # another process saved the same name first
                raise _exists(pin.name) from exc
            raise
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
    return target


def _copy(source: Path, destination: Path) -> None:
    try:
        shutil.copyfile(source, destination)
    except FileNotFoundError as exc:
        raise ConfigError(
            [
                LocatedError(
                    source.as_posix(),
                    "file of the run is missing",
                    fix="Run `vow trial run` again and pin that run.",
                )
            ]
        ) from exc


def load_pin(project_dir: Path, name: str) -> Pin:
    """Read the pin `name`.

    Raises `UsageError` (exit 3) if there is none or its folder was renamed, and
    `ConfigError` (exit 3) if `pin.yaml` is unreadable or invalid.
    """
    path = pin_dir(project_dir, name) / PIN_FILE
    if not path.is_file():
        raise UsageError(f"No pin named {name!r}.")
    pin = validate_model(load_yaml_file(path), Pin, {PIN_VERSION})
    if pin.name != name:
        raise UsageError(f"The folder {name!r} holds the pin {pin.name!r}. Rename it back.")
    return pin

"""Persist an explicit backend choice without crossing the platform/trial data boundary."""
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import keyword
import os
from pathlib import Path
from uuid import uuid4
import threading

_LOCK = threading.RLock()

from .ports import PORT_MAJORS


@dataclass(frozen=True)
class BackendChoice:
    backend: str
    harness: str | None = None
    ports: dict[str, str] = field(default_factory=dict)


class BackendNotChosen(ValueError):
    def __init__(self):
        self.reason = 'backend is not chosen'
        super().__init__(self.reason)


class Crossing(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def validate(choice) -> list[str]:
    errors = []
    if not isinstance(choice, BackendChoice):
        return ['A backend choice must be a BackendChoice.']
    if choice.backend not in ('platform', 'none', 'acp'):
        errors.append('The backend must be platform, none or acp.')
    if choice.backend == 'acp':
        if not isinstance(choice.harness, str) or not choice.harness.strip():
            errors.append('The acp backend needs a harness profile.')
    elif choice.harness is not None:
        errors.append('Only the acp backend takes a harness profile.')
    if not isinstance(choice.ports, dict):
        errors.append('The backend ports must be an object.')
    else:
        for name, entry in choice.ports.items():
            module, separator, function = entry.partition(':') if isinstance(entry, str) else ('', '', '')
            if (name not in PORT_MAJORS or separator != ':' or not function.isidentifier() or keyword.iskeyword(function)
                    or any(not part.isidentifier() or keyword.iskeyword(part) for part in module.split('.'))):
                errors.append(f'The {name} port needs a known port name and module:function implementation.')
    if choice.backend == 'platform' and choice.ports:
        errors.append('The platform is all or nothing: ports cannot be pointed at your own implementation when the backend is platform.')
    return errors


def _valid(choice):
    if errors := validate(choice):
        raise ValueError(' '.join(errors))
    return choice


def read(identity_dir) -> BackendChoice | None:
    path = Path(identity_dir) / 'backend.json'
    if not path.exists():
        return None
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(document, dict) or 'backend' not in document:
            raise ValueError('backend is required')
        if set(document) - {'backend', 'harness', 'ports'}:
            raise ValueError('unknown backend fields')
        return _valid(BackendChoice(document['backend'], document.get('harness'), document.get('ports', {})))
    except (OSError, ValueError, TypeError) as exc:
        raise ValueError(f'The saved backend is invalid: {exc}') from exc


def _write(identity_dir, choice):
    _valid(choice)
    folder = Path(identity_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'backend.json'
    temporary = folder / f'.backend-{uuid4().hex}.tmp'
    try:
        temporary.write_text(json.dumps({'backend': choice.backend, 'harness': choice.harness,
                                        'ports': choice.ports}, sort_keys=True), encoding='utf-8')
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _choice_lock(folder):
    with _LOCK:
        fd = os.open(folder / 'backend.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                if os.name == 'nt':
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def write(identity_dir, choice):
    _valid(choice)
    folder = Path(identity_dir)
    folder.mkdir(parents=True, exist_ok=True)
    with _choice_lock(folder):
        _check_boundary(read(folder), choice)
        _write(folder, choice)

def is_trial(choice):
    return choice.backend != 'platform' or bool(choice.ports)


def _label(harness):
    from .adapters.acp.profiles import ProfileError, load
    try:
        return load(harness, builtin_dir=Path(__file__).parent / 'profiles').label
    except ProfileError:
        return harness


def _check_boundary(previous, wanted, *, data_variable='DATA_DIR'):
    if previous is not None and (previous.backend == 'platform') != (wanted.backend == 'platform'):
        if previous.backend == 'platform':
            raise Crossing('This data folder belongs to a platform installation, so a trial never opens it: '
                'trial data has no protection. Start it without --backend, or give the trial its own folder '
                f'({data_variable}).')
        raise Crossing('This data folder holds a local trial, so the platform never opens it: its data was never '
                       f'protected. Use another folder for the platform ({data_variable}).')


def _reserve(identity_dir, wanted, *, data_variable='DATA_DIR'):
    _valid(wanted)
    folder = Path(identity_dir)
    folder.mkdir(parents=True, exist_ok=True)
    with _choice_lock(folder):
        previous = read(folder)
        _check_boundary(previous, wanted, data_variable=data_variable)
        _write(folder, wanted)
    return previous


def change(identity_dir, wanted, *, data_variable='DATA_DIR') -> tuple[BackendChoice, str]:
    previous = _reserve(identity_dir, wanted, data_variable=data_variable)
    if previous is not None and previous.backend != wanted.backend:
        before = 'the mock agent' if previous.backend == 'none' else _label(previous.harness)
        after = 'the mock agent' if wanted.backend == 'none' else _label(wanted.harness)
        return wanted, f'This trial now uses {after} instead of {before}. Your data is kept.'
    return wanted, 'The saved backend is used.'

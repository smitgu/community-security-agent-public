"""Portable clients for governed agent tasks."""

from .ports import PORT_MAJORS

__version__ = "0.1.0.dev0"
API_VERSION = 1


def check_bundle(folder) -> list[str]:
    """Return missing, changed or unrecorded files in a bundled package."""
    import hashlib
    import json
    from pathlib import Path
    root = Path(folder).resolve()
    try:
        record = json.loads((root / 'BUNDLE.json').read_text(encoding='utf-8'))
        hashes = record['files_sha256']
        if not isinstance(hashes, dict) or not hashes:
            return ['BUNDLE.json has no file hashes']
    except (OSError, ValueError, KeyError, TypeError):
        return ['BUNDLE.json is missing or invalid']
    problems = []
    for relative, expected in hashes.items():
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            problems.append(f'{relative}: missing')
        elif hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            problems.append(f'{relative}: changed')
    package = root / 'agent_backend_switch'
    for path in package.rglob('*'):
        if path.is_file() and '__pycache__' not in path.parts and path.suffix != '.pyc':
            relative = path.relative_to(root).as_posix()
            if relative not in hashes:
                problems.append(f'{relative}: unrecorded')
    return sorted(problems)

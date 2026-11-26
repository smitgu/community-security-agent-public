"""Read declarative ACP harness profiles without starting or importing a harness SDK."""
from dataclasses import dataclass
import json
from pathlib import Path


class ProfileError(ValueError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Profile:
    profile: int
    name: str
    label: str
    command: str
    args: tuple[str, ...]
    version: dict
    env: dict
    launch_config: dict
    tools: dict
    mcp_prefix: str
    takes_limits: tuple[str, ...]
    sign_in_help: str
    removes: tuple[str, ...]
    tested_at_releases: bool


def _strings(value, field):
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise ProfileError(f'The profile {field} must be an array of strings.')
    return tuple(value)


def load(name_or_path, *, builtin_dir) -> Profile:
    name = str(name_or_path)
    bare = not isinstance(name_or_path, Path) and '/' not in name and '\\' not in name and not name.endswith('.json')
    path = Path(builtin_dir) / f'{name}.json' if bare else Path(name_or_path)
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise ProfileError(f'The harness profile could not be read ({path}): {exc}') from exc
    fields = set(Profile.__dataclass_fields__)
    if not isinstance(value, dict) or set(value) != fields:
        raise ProfileError('The harness profile must contain exactly the declared profile fields.')
    if type(value['profile']) is not int or value['profile'] != 1:
        raise ProfileError('The harness profile needs profile version 1.')
    for field in ('name', 'label', 'command', 'mcp_prefix', 'sign_in_help'):
        if not isinstance(value[field], str) or not value[field].strip():
            raise ProfileError(f'The profile {field} must be a nonempty string.')
    for field in ('args', 'takes_limits', 'removes'):
        value[field] = _strings(value[field], field)
    version = value['version']
    if (not isinstance(version, dict) or set(version) != {'command', 'range'}
            or not isinstance(version['range'], str) or not version['range'].strip()
            or not _strings(version['command'], 'version.command')):
        raise ProfileError('The profile version needs a command and range.')
    if not isinstance(value['env'], dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in value['env'].items()):
        raise ProfileError('The profile env must map names to fixed strings.')
    launch = value['launch_config']
    if (not isinstance(launch, dict) or launch.get('kind') not in ('env-json', 'settings-file')
            or not isinstance(launch.get('variable'), str) or not launch['variable'] or not isinstance(launch.get('template'), dict)):
        raise ProfileError('The profile launch_config needs a kind, variable and JSON template.')
    if not isinstance(value['tools'], dict) or any(not isinstance(k, str) or v is not None and not isinstance(v, str)
                                                 for k, v in value['tools'].items()):
        raise ProfileError('The profile tools must map names to names or null.')
    if type(value['tested_at_releases']) is not bool:
        raise ProfileError('The profile tested_at_releases must be a boolean.')
    return Profile(**value)

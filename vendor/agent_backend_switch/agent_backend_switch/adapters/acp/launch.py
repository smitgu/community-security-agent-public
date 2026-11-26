"""Materialize a profile's fixed launch settings without task data or process execution."""
from collections.abc import Mapping
import json
import os
from pathlib import Path

from . import _failure
from .permissions import has_web, mapped_platform_tools
from .profiles import Profile


_RESERVED = {'CON', 'PRN', 'AUX', 'NUL'} | {
    prefix + digit for prefix in ('COM', 'LPT') for digit in '123456789¹²³'}


def _component(value, field):
    if (not isinstance(value, str) or not value or value != value.strip()
            or value in {'.', '..'} or value.endswith('.')
            or any(ord(char) < 32 or char in '/\\:*?"<>|' for char in value)
            or value.split('.', 1)[0].rstrip(' ').upper() in _RESERVED):
        raise ValueError(f'The {field} is not a safe path component: {value!r}')
    return value


def _expand(value, app_name):
    if isinstance(value, str):
        return value.replace('{app}', app_name)
    if isinstance(value, list):
        return [_expand(item, app_name) for item in value]
    if isinstance(value, dict):
        return {_expand(key, app_name): _expand(item, app_name) for key, item in value.items()}
    return value


def _variable(value):
    if not isinstance(value, str) or not value or '=' in value or '\x00' in value:
        raise ValueError('The launch variable must be a nonempty environment name without = or NUL.')
    return value


def _settings_path(data_dir, profile_name, agent_id):
    root = Path(data_dir).resolve()
    path = root / 'trial' / 'harness' / profile_name / f'{agent_id}.json'
    resolved = path.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError('The launch settings path leaves the owned data directory.')
    return path


def environment(profile: Profile, definition: dict, app_name: str, data_dir: Path) -> dict[str, str]:
    """Copy inherited/fixed environment and add only static per-agent configuration.

    The inputs contain no task text, task data or context token. The profile's
    command/version/arguments are never executed or changed here.
    """
    try:
        profile_name = _component(profile.name, 'profile name')
        if not isinstance(definition, Mapping):
            raise ValueError('The named-agent definition must be an object.')
        agent_id = _component(definition.get('id'), 'agent id')
        if not isinstance(app_name, str) or not app_name:
            raise ValueError('The app name must be a nonempty string.')
        launch = profile.launch_config
        variable = _variable(launch['variable'])
        template = _expand(launch['template'], app_name)
        mapped = mapped_platform_tools(definition, profile)
        kind = launch['kind']
        if kind == 'env-json':
            if has_web(definition, profile):
                permission = template.get('permission')
                if not isinstance(permission, dict):
                    raise ValueError('A web_allow launch template needs a permission object.')
                for tool in launch.get('web_allow', ()):
                    if tool in mapped:
                        permission[tool] = 'allow'
            value = json.dumps(template, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        elif kind == 'settings-file':
            tools = template.get('tools')
            if isinstance(tools, dict) and 'core' in tools:
                tools['core'] = list(mapped)
            value = json.dumps(template, ensure_ascii=False, allow_nan=False, indent=2) + '\n'
            path = _settings_path(data_dir, profile_name, agent_id)
            path.parent.mkdir(parents=True, exist_ok=True)
            # Recheck the resolved path after creating its parents too.
            path = _settings_path(data_dir, profile_name, agent_id)
            path.write_text(value, encoding='utf-8')
            value = str(path)
        else:
            raise ValueError(f'Unsupported launch configuration kind: {kind!r}')
        result = dict(os.environ)
        for name, fixed in profile.env.items():
            _variable(name)
            if not isinstance(fixed, str) or '\x00' in fixed:
                raise ValueError(f'The fixed environment value for {name!r} is not a valid string.')
            result[name] = fixed
        result[variable] = value
        return result
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        raise _failure(profile, 'harness_unavailable', f'The launch settings for {profile.label} could not be written.',
            detail=f'The launch settings for {profile.label} could not be written ({error}), so it was not started.') from error

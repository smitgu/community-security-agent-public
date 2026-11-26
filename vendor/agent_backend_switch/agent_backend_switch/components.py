"""Load app-owned definitions and skills and expose them as MCP resources."""
from __future__ import annotations

import json
import re
from pathlib import Path


def _safe_name(value):
    return isinstance(value, str) and re.fullmatch(r'[a-z0-9][a-z0-9.-]*', value) is not None and '..' not in value


def component_dirs(app):
    """The component folders an app names itself, as keyword arguments; an unnamed folder is left out."""
    given = (('definitions', getattr(app, 'definitions_dir', None)), ('skills', getattr(app, 'skills_dir', None)))
    return {key: value for key, value in given if value is not None}


def load_components(folder, *, definitions=None, skills=None):
    """Read the manifest, definitions and skills.

    Without `definitions` they are read from `folder/agents` and without `skills` from `folder/skills`; a folder
    given instead holds `manifest.json` and `<id>.json`, or `<name>/SKILL.md`, and every component must stay below it.
    A relative `definitions` or `skills` is relative to `folder`; an absolute one is used as it is.
    """
    root = Path(folder).resolve()
    agents_dir = root / 'agents' if definitions is None else (root / definitions).resolve()
    skills_dir = root / 'skills' if skills is None else (root / skills).resolve()
    agents_base = root if definitions is None else agents_dir
    skills_base = root if skills is None else skills_dir
    manifest_path = agents_dir / 'manifest.json'
    if definitions is not None and not manifest_path.resolve().is_relative_to(agents_dir):
        raise ValueError('component manifest is outside its folder')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not isinstance(manifest, dict) or type(manifest.get('schema')) is not int or manifest.get('schema') != 1:
        raise ValueError('the component manifest must have schema 1')
    agents, skill_texts = {}, {}
    for name in manifest.get('agents', ()):
        if not _safe_name(name):
            raise ValueError('invalid component agent name')
        path = (agents_dir / (name + '.json')).resolve()
        if not path.is_relative_to(agents_base):
            raise ValueError('component agent is outside its folder')
        agents[name] = json.loads(path.read_text(encoding='utf-8'))
    for name in manifest.get('skills', ()):
        if not _safe_name(name):
            raise ValueError('invalid component skill name')
        path = (skills_dir / name / 'SKILL.md').resolve()
        if not path.is_relative_to(skills_base):
            raise ValueError('component skill is outside its folder')
        skill_texts[name] = path.read_text(encoding='utf-8')
    return manifest, agents, skill_texts


def check_definition(obj, *, app, app_tools) -> list[str]:
    errors = []
    def error(field, reason):
        errors.append(f'{field}: {reason}')
    def shape(value, field, required, optional=()):
        if not isinstance(value, dict):
            error(field, 'must be an object')
            return {}
        for key in set(required) - value.keys():
            error(f'{field}.{key}', 'is required')
        for key in value.keys() - set(required) - set(optional):
            error(f'{field}.{key}', 'unknown field')
        return value
    def strings(value, field):
        if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
            error(field, 'must be an array of strings')
            return []
        return value
    obj = shape(obj, 'definition', ('schema', 'id', 'version', 'title', 'description', 'instructions', 'tools', 'limits', 'history', 'input', 'output'), ('needs',))
    if type(obj.get('schema')) is not int or obj.get('schema') != 1:
        error('schema', 'must be 1')
    name = obj.get('id')
    if (not isinstance(name, str) or len(name) > 64 or re.fullmatch(r'[a-z0-9]+(\.[a-z0-9][a-z0-9-]*)+', name) is None
            or name.split('.')[0] != app):
        error('id', 'must be a dotted identifier under this app')
    if not isinstance(obj.get('version'), str) or re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', obj['version']) is None:
        error('version', 'must be three dot-separated integers')
    for key, limit in (('title', 80), ('description', 400)):
        if not isinstance(obj.get(key), str) or not 1 <= len(obj[key]) <= limit:
            error(key, f'must have 1–{limit} characters')
    instructions = shape(obj.get('instructions'), 'instructions', ('skills',))
    strings(instructions.get('skills'), 'instructions.skills')
    tools = shape(obj.get('tools'), 'tools', ('platform', 'app'))
    strings(tools.get('platform'), 'tools.platform')
    for tool in strings(tools.get('app'), 'tools.app'):
        if tool not in app_tools:
            error('tools.app', f'tool {tool!r} is not offered by the app')
    def limits(value, field, base=None):
        value = shape(value, field, ('max_iterations', 'max_tokens', 'temperature') if base is None else (),
                      ('in_environment',) if base is None else ('max_iterations', 'max_tokens', 'temperature'))
        merged = {**(base or {}), **value}
        for key, maximum in (('max_iterations', None), ('max_tokens', 1_000_000)):
            number = merged.get(key)
            if type(number) is not int or number < 1 or maximum is not None and number > maximum:
                error(f'{field}.{key}', 'must be a positive integer within its limit')
        temperature = merged.get('temperature')
        if type(temperature) not in (float, int) or not 0 <= temperature <= 2:
            error(f'{field}.temperature', 'must be a number from 0 to 2')
        if 'in_environment' in value:
            limits(value['in_environment'], field + '.in_environment', {key: item for key, item in merged.items() if key != 'in_environment'})
    limits(obj.get('limits'), 'limits')
    if obj.get('history') not in ('none', 'context'):
        error('history', "must be 'none' or 'context'")
    media = shape(obj.get('input'), 'input', ('media_types',))
    types = strings(media.get('media_types'), 'input.media_types')
    if not types or not set(types) <= {'text/plain', 'application/json'}:
        error('input.media_types', 'must contain only text/plain or application/json')
    output = shape(obj.get('output'), 'output', ('media_type',), ('schema',))
    if output.get('media_type') not in ('text/plain', 'application/json'):
        error('output.media_type', 'must be text/plain or application/json')
    if 'schema' in output:
        from jsonschema import Draft202012Validator, SchemaError
        try:
            if not isinstance(output['schema'], dict):
                raise ValueError('must be a JSON Schema object')
            Draft202012Validator.check_schema(output['schema'])
        except (SchemaError, ValueError) as exc:
            error('output.schema', str(exc))
    needs = shape(obj.get('needs', {}), 'needs', (), ('task_handle',))
    if type(needs.get('task_handle', False)) is not bool:
        error('needs.task_handle', 'must be a boolean')
    return errors


def serve_components(server, *, manifest, agents, skills):
    from mcp.server.lowlevel.helper_types import ReadResourceContents
    from mcp.types import Resource
    from pydantic import AnyUrl
    values = {'components://manifest': (json.dumps(manifest, ensure_ascii=False), 'application/json')}
    values.update({f'components://agents/{name}': (json.dumps(value, ensure_ascii=False), 'application/json') for name, value in agents.items()})
    values.update({f'components://skills/{name}': (value, 'text/markdown') for name, value in skills.items()})
    @server.list_resources()
    async def list_resources():
        return [Resource(uri=AnyUrl(uri), name=uri.rsplit('/', 1)[-1], mimeType=mime) for uri, (_value, mime) in values.items()]
    @server.read_resource()
    async def read_resource(uri):
        key = str(uri)
        if key not in values:
            raise ValueError(f'No component {key}')
        value, mime = values[key]
        return [ReadResourceContents(content=value, mime_type=mime)]

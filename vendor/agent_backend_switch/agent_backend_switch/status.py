"""Render backend status and the trial banner from declared capabilities."""
from dataclasses import dataclass

from .capabilities import LACKS
from .ports import Unavailable

LINK_LABEL = 'What is missing'
TRIAL_WARNING = 'Local trial — not protected. Use sample data only.'


@dataclass(frozen=True)
class PortStatus:
    port: str
    implementation: str
    real: bool
    description: str
    lacks: tuple[str, ...]


_NONE = {
    'agent': 'Agent: the mock agent (no model). Answers are fixed examples, not analyses.',
    'identity': "Sign-in: none (local trial). Anyone using this computer's browser, and any program on this computer, acts as you.",
    'records': 'Storage: this computer only. Not encrypted by the app, not backed up. No separation between organizations: you are a member of each.',
    'knowledge': 'Search over shared records and the provenance graph: not available in the local trial.',
    'disclosure': "What is shared is prepared by the trial's provider on this computer. It looks for your listed terms, the app's own patterns and common secret formats; it does not look for names, places or other personal data.",
    'models': 'Model: mock.',
}


def status(ports) -> list[PortStatus]:
    rows = []
    for name, record in ports.records_by_port.items():
        implementation = ports._implementations[name]
        value = getattr(ports, name)
        if isinstance(value, Unavailable):
            description = value.reason
        elif implementation.startswith('yours:'):
            description = record.note
        elif implementation.startswith('platform:'):
            description = f'{name.capitalize()}: provided by {ports.platform_name}.'
        else:
            description = _NONE[name]
            if name == 'agent':
                description += '\nMasking: not available in the local trial. No model is called: the agent is a mock.'
            if ports.choice.backend == 'acp':
                label = ports._profile.label
                if name == 'agent':
                    version = f' {record.card_version}' if record.card_version else ''
                    lines = [f"Agent: {label}{version} on this computer, with the model set in {label}'s own settings.",
                        "Approvals: none. The harness is started with this agent's tools only, and the app's tools answer this run only. "
                        "The harness's own permission prompts are answered automatically from that list.",
                        f'Masking: not available in the local trial. Text reaches the model provider of {label} as written.']
                    if not ports._profile.takes_limits:
                        lines.append(f"Temperature and output limit: set in {label}'s own settings, not by the agent's definition.")
                    description = '\n'.join(lines)
                elif name == 'records':
                    description += f' {label} also keeps its own copy of each conversation in its own folders. Deleting the trial\'s data folder does not delete them.'
                elif name == 'models':
                    selected = getattr(value, "status_label", None) or f"the model set in {label}"
                    description = f'Model: {selected}.'
        rows.append(PortStatus(name, implementation, implementation.startswith(('platform:', 'acp:'))
            and not isinstance(value, Unavailable), description, record.lacks))
    return rows

def banner(statuses) -> str | None:
    if not any(not row.implementation.startswith('platform:') for row in statuses):
        return None
    missing = {name for row in statuses for name in row.lacks}
    words = ', '.join(words for name, words in LACKS.items() if name in missing)
    if words:
        return f'{TRIAL_WARNING} Missing: {words}.'
    return TRIAL_WARNING

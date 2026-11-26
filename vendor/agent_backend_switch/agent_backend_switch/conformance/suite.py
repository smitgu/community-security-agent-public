"""Portable task conformance cases; a factory owns its platform's setup and controls."""
from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from ..capabilities import LocalDefinition, check, read_a2a, readiness_a2a
from ..outcomes import Handling, NotCompleted, Pause, PLATFORM_OUTCOME_CODES
from ..tasks import TaskClient
from .fake_platform import Script


class Platform(Protocol):
    base_url: str
    outcome_codes: frozenset[str]
    def token(self, person: str) -> str: ...
    def agent(self, script: Script) -> str: ...
    def decide(self, task_id: str, approve: bool): ...
    def close(self): ...


def _client(platform):
    return TaskClient(platform.base_url, lambda: platform.token('person'), timeout=20)


def completion_text(platform):
    name = platform.agent(Script(answer_text='A complete answer.'))
    with _client(platform) as client:
        answer = client.run(name, text='Question.')
        assert answer.state == 'completed' and answer.answer_text == 'A complete answer.'


def completion_json(platform):
    name = platform.agent(Script(answer_json={'answer': 42}))
    with _client(platform) as client:
        answer = client.run(name, text='Question.')
        assert answer.state == 'completed' and answer.answer_json == {'answer': 42}


def progress(platform):
    name = platform.agent(Script(progress=({'seq': 1, 'kind': 'text', 'text': 'Reading evidence.'},)))
    with _client(platform) as client:
        seen = []
        result = client.run(name, text='Question.', on_progress=seen.append)
        assert result.state == 'completed'
        if read_a2a(platform.base_url, lambda: platform.token('person')).streaming:
            assert [value.text for value in seen if value.kind == 'text'] == ['Reading evidence.']
            sequences = [value.seq for value in seen]
            assert all(value > 0 for value in sequences)
            assert sequences == sorted(set(sequences))


def _paused(platform, client):
    name = platform.agent(Script(pause=Pause('approval', 'decision', 'Approve the proposal.')))
    try:
        client.run(name, text='Question.')
    except NotCompleted as paused:
        assert paused.code == 'needs_approval' and paused.pause and paused.task_id
        return paused
    raise AssertionError('the task did not wait for a decision')


def approval_continuation(platform):
    with _client(platform) as client:
        paused = _paused(platform, client)
        platform.decide(paused.task_id, True)
        assert client.follow(paused.task_id).state == 'completed'


def reject(platform):
    with _client(platform) as client:
        paused = _paused(platform, client)
        client.reject(paused.task_id, 'Withdraw the proposal.')
        answer = client.cancel(paused.task_id)
        assert answer.said in {'already ended', 'this platform cannot cancel; the task runs to the end'}


def cancel(platform):
    with _client(platform) as client:
        paused = _paused(platform, client)
        answer = client.cancel(paused.task_id)
        assert answer.state == 'canceled' or answer.said == 'this platform cannot cancel; the task runs to the end'


def cancel_all(platform):
    with _client(platform) as client:
        first = _paused(platform, client)
        second = _paused(platform, client)
        answers = client.cancel_all()
        assert {first.task_id, second.task_id} <= {answer.task_id for answer in answers}
        assert all(answer.state == 'canceled' or answer.said == 'this platform cannot cancel; the task runs to the end'
                   for answer in answers)


def reconnect(platform):
    name = platform.agent(Script(cut_stream=True, answer_text='The connection continued.'))
    with _client(platform) as client:
        assert client.run(name, text='Question.').answer_text == 'The connection continued.'


def each_outcome(platform):
    """A fixture may prepare real conditions with an optional run_outcome control."""
    with _client(platform) as client:
        for code in sorted(PLATFORM_OUTCOME_CODES):
            name = platform.agent(Script(outcome_code=code))
            try:
                control = getattr(platform, 'run_outcome', None)
                if control is None:
                    client.run(name, text='Question.')
                else:
                    control(client, name, code)
            except NotCompleted as refused:
                assert refused.code == code, (code, refused.code)
            else:
                raise AssertionError(f'{code} was returned as a completed answer')


def required_extension(platform):
    name = platform.agent(Script(required_extension='model'))
    with _client(platform) as client:
        try:
            client.run(name, text='Question.')
        except NotCompleted as refused:
            assert refused.code == 'extension_required'
        else:
            raise AssertionError('a required extension was not activated')


def handling_model_route(platform):
    name = platform.agent(Script(handling_model_route=True))
    with _client(platform) as client:
        try:
            client.run(name, text='Question.', handling=Handling('RED', ('in-environment',)))
        except NotCompleted as refused:
            assert refused.code == 'handling_model_route'
        else:
            raise AssertionError('the restricted model route was used')


def digest_mismatch(platform):
    name = platform.agent(Script())
    token = lambda: platform.token('person')
    record = read_a2a(platform.base_url, token)
    actual = readiness_a2a(platform.base_url, token, name)
    if not record.extended_card:
        local = LocalDefinition(name, {}, 'sha256:another-definition')
        assert not check({name: local}, record, {name: actual})[0].on
        return
    assert actual.get('definition', {}).get('digest')
    local = LocalDefinition(name, {}, 'sha256:another-definition')
    result = check({name: local}, record, {name: actual})[0]
    assert not result.on and result.reason == "the platform has another version of this agent: import the app's agents again"


def outcome_codes_equal(platform):
    assert platform.outcome_codes == PLATFORM_OUTCOME_CODES


def cases() -> list[Callable[[Platform], None]]:
    return [completion_text, completion_json, progress, approval_continuation, reject, cancel, cancel_all,
            reconnect, each_outcome, required_extension, handling_model_route, digest_mismatch, outcome_codes_equal]

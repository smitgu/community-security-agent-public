"""Task transport preserves typed outcomes, identity, progress, usage and Stop."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import socket
import threading
from urllib.parse import quote

import httpx
import pytest

from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
from agent_backend_switch.outcomes import NotCompleted, OUTCOME_CODES, Pause, Pseudonymization
from agent_backend_switch.tasks import TaskClient
from conftest import WAIT
from risk_triage.agent import Agent
from risk_triage.llm import AgentClient
from risk_triage import wording
from test_tasks import task


AGENT = "orrery.chat"


def test_each_typed_outcome_is_preserved_without_reading_its_detail():
    with FakePlatform({}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member")) as raw:
            for code in sorted(OUTCOME_CODES):
                name = platform.agent(Script(outcome_code=code))
                client = AgentClient(raw, person="user:member", organization=None)
                with pytest.raises(NotCompleted) as ended:
                    client.run(name, text="Read this record.")
                assert ended.value.code == code
                assert wording.sentence(ended.value) == wording.SENTENCES[code]
                assert len(client.calls) == 1 and not client.calls[0].ok
            assert len(platform.calls) == len(OUTCOME_CODES)


def test_model_route_and_fresh_pseudonymization_are_supported_fields():
    from agent_backend_switch import namespace as ns

    with FakePlatform({AGENT: Script(answer_json={"answer": "done"})}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization="kairos-pay")
            client.model = "vertex:model"
            terms = [{"text": "project name", "replacement": "project"}]
            client.pseudonymization = lambda: Pseudonymization("standard", tuple(terms))
            client.run(AGENT, text="Question.")
            terms[:] = [{"text": "current project name", "replacement": "project"}]
            client.run(AGENT, text="Next question.")
            first, second = platform.calls
            assert first["metadata"][ns.uri("model")] == {"route": "vertex:model"}
            assert first["metadata"][ns.uri("pseudonymization")]["terms"][0]["text"] == "project name"
            assert second["metadata"][ns.uri("pseudonymization")]["terms"][0]["text"] == "current project name"
            assert first["person"] == second["person"] == "member"


def test_default_pseudonymization_respects_the_organizations_as_written_choice():
    assert Pseudonymization.default_for({}) == Pseudonymization("standard")
    for preset in ("off", "audit"):
        assert Pseudonymization.default_for({"pseudonymization": {"organization_preset": preset}}) is None
    for preset in ("standard", "strict", None):
        assert Pseudonymization.default_for({"pseudonymization": {"organization_preset": preset}}) == Pseudonymization("standard")


def test_a_broken_stream_is_followed_as_one_task_and_one_call_record():
    with FakePlatform({AGENT: Script(cut_stream=True, answer_text="The complete answer.")}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            result = client.run(AGENT, text="Question.")
            assert result.answer_text == "The complete answer."
            assert len({call["task_id"] for call in platform.calls}) == 1
            assert len(client.calls) == 1 and client.calls[0].ok
            assert client.calls[0].run_id == result.run.run_id
            assert client.calls[0].tokens == result.run.token_usage


def test_a_callback_failure_does_not_leave_its_task_running():
    with FakePlatform({AGENT: Script(progress=({"seq": 1, "kind": "text", "text": "Reading."},))}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)

            def unavailable_screen(progress):
                raise ValueError("the screen could not receive this event")

            with pytest.raises(ValueError, match="screen could not receive"):
                client.run(AGENT, text="Question.", on_progress=unavailable_screen)
            assert client.task_id
            assert task(platform, client.task_id)["status"]["state"] in {
                "TASK_STATE_CANCELED", "TASK_STATE_COMPLETED", "TASK_STATE_FAILED"}
            assert len(client.calls) == 1 and not client.calls[0].ok


def test_a_connection_failure_uses_a_typed_sentence_and_starts_no_later_task():
    unused = socket.socket()
    unused.bind(("127.0.0.1", 0))
    address = "http://127.0.0.1:" + str(unused.getsockname()[1])
    unused.close()
    with TaskClient(address, lambda: "fake:member", timeout=2, agents=[AGENT]) as raw:
        client = AgentClient(raw, person="user:member", organization=None)
        with pytest.raises(NotCompleted) as ended:
            client.run(AGENT, text="Question.")
        assert ended.value.code in {"executor_unavailable", "interrupted", "timed_out"}
        assert wording.sentence(ended.value) == wording.SENTENCES[ended.value.code]
        assert client.task_id is None
        assert len(client.calls) == 1 and not client.calls[0].ok


def test_stop_before_a_task_starts_requests_no_platform_work():
    with FakePlatform({AGENT: Script()}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            assert client.stop() is None
            with pytest.raises(NotCompleted) as stopped:
                client.run(AGENT, text="Do not start.")
            assert stopped.value.code == "stopped"
            assert platform.calls == [] and client.calls == []


def test_stop_after_completion_says_it_already_ended():
    with FakePlatform({AGENT: Script()}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            result = client.run(AGENT, text="Question.")
            stopped = client.stop()
            assert stopped.task_id == result.task_id and stopped.said == "already ended"
            assert stopped.state == "completed"


@contextmanager
def _paused_stop(*, gaps=frozenset()):
    waiting, release = threading.Event(), threading.Event()

    def progress(event):
        if event.kind == "wait":
            waiting.set()
            assert release.wait(WAIT), "the controlled Task reader was not released"

    scripts = {AGENT: Script(pause=Pause("input", "stop-test", "Choose a record.")),
               "other.chat": Script(pause=Pause("input", "other-app", "Choose another record."))}
    with FakePlatform(scripts, gaps=gaps) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            with ThreadPoolExecutor(max_workers=1) as workers:
                result = workers.submit(client.run, AGENT, "A controlled pending Task.", on_progress=progress)
                try:
                    assert waiting.wait(WAIT), "the actual Task did not reach its input pause"
                    yield platform, raw, client, result, release
                finally:
                    platform.gaps = frozenset()
                    if client.task_id:
                        raw.cancel(client.task_id)
                    release.set()
                    with pytest.raises(NotCompleted):
                        result.result(timeout=WAIT)


def _task_state(platform, task_id, *, person="member", agent=AGENT):
    response = httpx.get(platform.base_url + "/a2a/v1/" + quote(agent, safe="") + "/tasks/" + quote(task_id, safe=""),
        headers={"Authorization": "Bearer " + platform.token(person), "A2A-Version": "1.0"}, timeout=10)
    assert response.status_code == 200
    return response.json()["status"]["state"]


def test_stop_retries_an_unknown_acknowledgement_for_only_the_same_real_task(monkeypatch):
    from a2a.utils.errors import InvalidParamsError

    with _paused_stop() as (platform, raw, client, result, release), ExitStack() as controls:
        other_person = controls.enter_context(TaskClient(platform.base_url, lambda: platform.token("other-person"),
                                                        agents=[AGENT]))
        other_app = controls.enter_context(TaskClient(platform.base_url, lambda: platform.token("member"),
                                                     agents=["other.chat"]))
        kept = []
        for owner, agent, person in ((raw, AGENT, "member"), (other_person, AGENT, "other-person"),
                                     (other_app, "other.chat", "member")):
            with pytest.raises(NotCompleted) as paused:
                owner.run(agent, text="Keep this independent Task.")
            kept.append((owner, paused.value.task_id, person, agent))
        try:
            attempted = []

            async def outside_cancel_unavailable(params, context):
                attempted.append(params.id)
                raise InvalidParamsError("This peer cannot confirm cancellation now.",
                                         data={"code": "executor_unavailable"})

            # Only the outside server refuses a real wire request; the client and SDK are untouched.
            with monkeypatch.context() as outside:
                outside.setattr(platform._handler, "on_cancel_task", outside_cancel_unavailable)
                first = client.stop()
            assert first.state == "unknown" and attempted == [client.task_id]
            assert _task_state(platform, client.task_id) == "TASK_STATE_INPUT_REQUIRED"
            second = client.stop()
            assert second.task_id == first.task_id and second.state == "canceled"
            for _, task_id, person, agent in kept:
                assert _task_state(platform, task_id, person=person, agent=agent) == "TASK_STATE_INPUT_REQUIRED"
        finally:
            for owner, task_id, _, _ in kept:
                owner.cancel(task_id)


def test_unconfirmed_stop_ends_only_the_reader_and_keeps_the_same_task_reachable():
    with _paused_stop(gaps=frozenset({"cancel"})) as (platform, raw, client, result, release):
        task_id, context_id = client.task_id, client.context_id
        first = client.stop()
        assert first.task_id == task_id and first.state == "input_required"
        release.set()
        with pytest.raises(NotCompleted) as interrupted:
            result.result(timeout=WAIT)
        assert interrupted.value.code == "interrupted"
        assert interrupted.value.outcome.get("stop_requested") is True
        assert interrupted.value.outcome.get("cancel_confirmed") is False
        assert (interrupted.value.task_id, interrupted.value.context_id) == (task_id, context_id)
        assert _task_state(platform, task_id) == "TASK_STATE_INPUT_REQUIRED"
        assert len(platform.calls) == 1
        platform.gaps = frozenset()
        retried = client.stop()
        assert retried.task_id == task_id and retried.state == "canceled"
        assert _task_state(platform, task_id) == "TASK_STATE_CANCELED"


def test_stop_keeps_a_terminal_cancel_acknowledgement_idempotent():
    with _paused_stop() as (platform, raw, client, result, release):
        first = client.stop()
        assert first.state == "canceled"
        platform.gaps = frozenset({"cancel"})
        assert client.stop() is first
        assert _task_state(platform, first.task_id) == "TASK_STATE_CANCELED"


def test_local_stop_interruption_does_not_retry_new_work_but_ordinary_interruption_does(A):
    from orrery.analysis import passing
    from orrery.first_line import failed

    ordinary = NotCompleted("interrupted", detail="The transport lost its answer.")
    requested_stop = NotCompleted("interrupted", outcome={"stop_requested": True, "cancel_confirmed": False})
    assert passing(ordinary) is True
    assert failed({"attempts": 0}, ordinary)["retry"] is not None
    assert passing(requested_stop) is False
    assert failed({"attempts": 0}, requested_stop)["retry"] is None


def test_stopping_all_orrery_work_keeps_another_apps_task():
    waiting, release = threading.Event(), threading.Event()
    other_agent = "another.chat"
    with FakePlatform({AGENT: Script(pause=Pause("input", "one", "Choose a record.")),
                       other_agent: Script(pause=Pause("input", "other", "Choose another record."))}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[other_agent]) as other:
                with pytest.raises(NotCompleted) as kept:
                    other.run(other_agent, text="Another app's question.")
                client = AgentClient(raw, person="user:member", organization=None)

                def event(kind, value):
                    if kind == "wait":
                        waiting.set()
                        assert release.wait(WAIT)

                with ThreadPoolExecutor(max_workers=1) as workers:
                    answer = workers.submit(Agent(client, AGENT, on_event=event).run, "Orrery's question.")
                    try:
                        assert waiting.wait(WAIT) and AgentClient.going() >= 1
                        stopped = AgentClient.stop_all()
                        assert client.task_id in {item.task_id for item in stopped if item.state == "canceled"}
                        response = httpx.get(platform.base_url + "/a2a/v1/" + quote(other_agent, safe="") + "/tasks/" +
                            quote(kept.value.task_id, safe=""), headers={"Authorization": "Bearer " + platform.token("member"),
                                                                    "A2A-Version": "1.0"}, timeout=10)
                        assert response.status_code == 200
                        assert response.json()["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
                        release.set()
                        with pytest.raises(NotCompleted) as ended:
                            answer.result(timeout=WAIT)
                        assert ended.value.code == "stopped"
                    finally:
                        release.set()
                        if not answer.done():
                            client.stop()
                        other.cancel(kept.value.task_id)


def test_each_task_checks_its_actor_before_start_and_before_consuming_an_answer():
    events = []
    with FakePlatform({AGENT: Script(answer_text="Read.")}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            client.before = lambda: events.append("before")
            client.ended = lambda started, outcome: events.append(("ended", outcome))
            assert client.run(AGENT, text="Question.").answer_text == "Read."
            assert events == ["before", ("ended", None)]


def test_a_task_result_is_unused_when_the_actor_ended_while_it_ran():
    class WorkEnded(Exception):
        pass

    with FakePlatform({AGENT: Script(answer_text="An answer not used.")}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = AgentClient(raw, person="user:member", organization=None)

            def ended(started, outcome):
                raise WorkEnded("the actor's work ended")

            client.ended = ended
            with pytest.raises(WorkEnded):
                client.run(AGENT, text="Question.")
            assert len(platform.calls) == 1
            assert len(client.calls) == 1 and not client.calls[0].ok
            assert client.calls[0].error == "the actor's work ended"


def test_a_persons_run_limit_says_to_ask_again_without_claiming_a_retry(tmp_path, A):
    from orrery.chat import Chat
    from orrery.store import JsonFile

    with FakePlatform({AGENT: Script(outcome_code="run_limit")}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            llm = AgentClient(raw, person="user:member", organization=None)

            class Member:
                actor, model = None, "scripted"

                def __init__(self):
                    self.llm = llm

                def run(self, agent, message, *, data=None, context_id=None, on_event=None, **options):
                    return Agent(self.llm, agent, data=data, on_event=on_event).run(message, context_id=context_id)

            turn = Chat(JsonFile(tmp_path / "chat.json", {"turns": []}), lambda event: None, "org:kairos-pay").ask(
                Member(), AGENT, "Ana", "Does the advisory concern us?")
            assert (turn["status"], turn["code"]) == ("not-completed", "run_limit")
            assert "ask again" in turn["error"].lower() and "tried again" not in turn["error"].lower()
            assert len(platform.calls) == 1


def test_stop_all_returns_each_owned_wrappers_actual_cancellation():
    waiting, release = [threading.Event(), threading.Event()], threading.Event()
    other_agent = "another.chat"
    scripts = {AGENT: Script(pause=Pause("input", "owned", "Choose a record.")),
               other_agent: Script(pause=Pause("input", "retained", "Choose another record."))}
    with FakePlatform(scripts) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw, \
                TaskClient(platform.base_url, lambda: platform.token("member"), agents=[other_agent]) as other:
            with pytest.raises(NotCompleted) as retained:
                other.run(other_agent, text="Keep another app's task.")
            clients = [AgentClient(raw, person="user:member", organization=None) for _ in waiting]

            def progress(index):
                def observed(event):
                    if event.kind == "wait":
                        waiting[index].set()
                        assert release.wait(WAIT), "the owned Task reader was not released"
                return observed

            with ThreadPoolExecutor(max_workers=2) as workers:
                results = [workers.submit(client.run, AGENT, f"Owned question {index}.", on_progress=progress(index))
                           for index, client in enumerate(clients)]
                try:
                    assert all(event.wait(WAIT) for event in waiting)
                    owned = {client.task_id for client in clients}
                    assert len(owned) == 2 and None not in owned
                    answers = AgentClient.stop_all()
                    canceled = {answer.task_id: answer for answer in answers if answer.state == "canceled"}
                    assert owned <= set(canceled)
                    for client in clients:
                        assert client.stop() is canceled[client.task_id]
                        assert not client.stop_pending
                        assert _task_state(platform, client.task_id) == "TASK_STATE_CANCELED"
                    assert _task_state(platform, retained.value.task_id, agent=other_agent) == "TASK_STATE_INPUT_REQUIRED"
                    release.set()
                    for client, result in zip(clients, results):
                        with pytest.raises(NotCompleted) as ended:
                            result.result(timeout=WAIT)
                        assert ended.value.code == "stopped" and ended.value.task_id == client.task_id
                finally:
                    release.set()
                    for client in clients:
                        if client.task_id:
                            raw.cancel(client.task_id)
                    other.cancel(retained.value.task_id)
                    for result in results:
                        with pytest.raises(NotCompleted):
                            result.result(timeout=WAIT)


@pytest.mark.parametrize("mode", ["unsupported", "refused"])
def test_stop_all_keeps_an_unconfirmed_task_pending(mode, monkeypatch):
    from a2a.utils.errors import InvalidParamsError

    gaps = frozenset({"cancel"}) if mode == "unsupported" else frozenset()
    with _paused_stop(gaps=gaps) as (platform, raw, client, result, release):
        task_id, context_id = client.task_id, client.context_id
        attempted = []

        async def outside_cancel_unavailable(params, context):
            attempted.append(params.id)
            raise InvalidParamsError("This peer cannot confirm cancellation now.",
                                     data={"code": "executor_unavailable"})

        with monkeypatch.context() as outside:
            if mode == "refused":
                outside.setattr(platform._handler, "on_cancel_task", outside_cancel_unavailable)
            answers = [answer for answer in AgentClient.stop_all() if answer.task_id == task_id]
            assert len(answers) == 1 and answers[0].state == "input_required"
            if mode == "refused":
                assert attempted == [task_id]
            assert client.stop_pending
            assert _task_state(platform, task_id) == "TASK_STATE_INPUT_REQUIRED"
            release.set()
            with pytest.raises(NotCompleted) as interrupted:
                result.result(timeout=WAIT)
            assert interrupted.value.code == "interrupted"
            assert interrupted.value.outcome.get("stop_requested") is True
            assert interrupted.value.outcome.get("cancel_confirmed") is False
            assert (interrupted.value.task_id, interrupted.value.context_id) == (task_id, context_id)
            assert _task_state(platform, task_id) == "TASK_STATE_INPUT_REQUIRED"
            assert len(platform.calls) == 1
        platform.gaps = frozenset()
        retried = client.stop()
        assert retried.task_id == task_id and retried.state == "canceled"
        assert _task_state(platform, task_id) == "TASK_STATE_CANCELED"


def test_a_stop_from_the_progress_callback_waits_for_its_one_actual_cancellation_reply(monkeypatch):
    import asyncio

    canceled, reply_released = threading.Event(), threading.Event()
    attempted, returned = [], []
    with FakePlatform({AGENT: Script(pause=Pause("input", "delayed-stop", "Choose a record."))}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT], timeout=WAIT) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            actual_cancel = platform._handler.on_cancel_task

            async def delayed_reply(params, context):
                attempted.append(params.id)
                task = await actual_cancel(params, context)
                canceled.set()
                assert await asyncio.to_thread(reply_released.wait, WAIT), "the actual cancellation reply was not released"
                return task

            def stop_from_callback(event):
                if event.kind == "wait":
                    returned.append(client.stop())

            with monkeypatch.context() as outside:
                outside.setattr(platform._handler, "on_cancel_task", delayed_reply)
                with ThreadPoolExecutor(max_workers=1) as workers:
                    answer = workers.submit(client.run, AGENT, "A held Task.", on_progress=stop_from_callback)
                    try:
                        assert canceled.wait(WAIT), "the actual cancellation did not reach the outside peer"
                        task_id = client.task_id
                        assert task_id and returned == [None]
                        assert _task_state(platform, task_id) == "TASK_STATE_CANCELED"
                        assert client.stop_pending
                        assert not answer.done(), "the reader ended before its cancellation reply arrived"
                        reply_released.set()
                        with pytest.raises(NotCompleted) as ended:
                            answer.result(timeout=WAIT)
                        assert ended.value.code == "stopped" and ended.value.task_id == task_id
                        stopped = client.stop()
                        assert stopped.task_id == task_id and stopped.state == "canceled"
                        assert not client.stop_pending
                        assert attempted == [task_id] and len(platform.calls) == 1
                    finally:
                        reply_released.set()
                        if client.task_id:
                            raw.cancel(client.task_id)
                        with pytest.raises(NotCompleted):
                            answer.result(timeout=WAIT)


@pytest.mark.parametrize("first", ["global", "individual"])
def test_global_stop_waits_for_real_replies_for_two_readers_and_keeps_another_app(first, monkeypatch):
    import asyncio
    import time
    from collections import Counter
    from conftest import eventually

    waiting = [threading.Event(), threading.Event()]
    exception_entries = [threading.Event() for _ in waiting]
    readers_released, reply_released, canceled = threading.Event(), threading.Event(), threading.Event()
    attempted = []
    other_agent = "another.chat"
    scripts = {AGENT: Script(pause=Pause("input", "global-owned", "Choose a record.")),
               other_agent: Script(pause=Pause("input", "global-retained", "Choose another record."))}
    with FakePlatform(scripts) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT], timeout=WAIT) as raw, \
                TaskClient(platform.base_url, lambda: platform.token("member"), agents=[other_agent], timeout=WAIT) as other:
            with pytest.raises(NotCompleted) as retained:
                other.run(other_agent, text="Keep another app's Task.")
            clients = [AgentClient(raw, person="user:member", organization=None) for _ in waiting]
            actual_cancel = platform._handler.on_cancel_task

            async def delayed_reply(params, context):
                attempted.append(params.id)
                task = await actual_cancel(params, context)
                canceled.set()
                assert await asyncio.to_thread(reply_released.wait, WAIT), "the global cancellation reply was not released"
                return task

            def progress(index):
                def observed(event):
                    if event.kind == "wait":
                        waiting[index].set()
                        assert readers_released.wait(WAIT), "the owned reader was not released"
                return observed

            def producer_entry(index, original):
                def observed(error):
                    result = original(error)
                    exception_entries[index].set()
                    return result
                return observed

            with monkeypatch.context() as outside:
                outside.setattr(platform._handler, "on_cancel_task", delayed_reply)
                for index, client in enumerate(clients):
                    outside.setattr(client, "_producer_run", producer_entry(index, client._producer_run))
                with ThreadPoolExecutor(max_workers=5) as workers:
                    readers = [workers.submit(client.run, AGENT, f"Owned global question {index}.",
                                              on_progress=progress(index)) for index, client in enumerate(clients)]
                    direct = global_stop = overlap = None
                    try:
                        assert all(event.wait(WAIT) for event in waiting)
                        task_ids = [client.task_id for client in clients]
                        assert len(set(task_ids)) == 2 and None not in task_ids
                        if first == "individual":
                            direct = workers.submit(clients[0].stop)
                            assert canceled.wait(WAIT)
                        global_stop = workers.submit(AgentClient.stop_all)
                        assert eventually(lambda: all(client.stop_pending for client in clients))
                        assert canceled.wait(WAIT)
                        assert _task_state(platform, attempted[0]) == "TASK_STATE_CANCELED"
                        assert _task_state(platform, retained.value.task_id, agent=other_agent) == "TASK_STATE_INPUT_REQUIRED"
                        # Both readers proceed before either owned cancellation reply is released.
                        readers_released.set()
                        entry_deadline = time.monotonic() + WAIT
                        assert all(event.wait(max(0.0, entry_deadline - time.monotonic()))
                                   for event in exception_entries), "both readers did not reach their actual exception paths"
                        assert all(not reader.done() for reader in readers)
                        if first == "global":
                            overlap = workers.submit(clients[0].stop)
                            assert overlap.result(timeout=WAIT) is None
                        else:
                            assert attempted == [task_ids[0]]
                        reply_released.set()
                        answers = global_stop.result(timeout=WAIT)
                        if direct is not None:
                            answers = [direct.result(timeout=WAIT), *answers]
                        actual = {answer.task_id: answer for answer in answers if answer.state == "canceled"}
                        assert set(task_ids) <= set(actual)
                        for client, reader in zip(clients, readers):
                            with pytest.raises(NotCompleted) as ended:
                                reader.result(timeout=WAIT)
                            assert ended.value.code == "stopped" and ended.value.task_id == client.task_id
                            assert client.stop() is actual[client.task_id]
                            assert not client.stop_pending
                            assert _task_state(platform, client.task_id) == "TASK_STATE_CANCELED"
                        assert Counter(attempted) == Counter({task_id: 1 for task_id in task_ids})
                        assert _task_state(platform, retained.value.task_id, agent=other_agent) == "TASK_STATE_INPUT_REQUIRED"
                        assert len(platform.calls) == 3
                    finally:
                        readers_released.set()
                        reply_released.set()
                        for operation in (direct, global_stop, overlap):
                            if operation is not None:
                                operation.result(timeout=WAIT)
                        for client in clients:
                            if client.task_id:
                                raw.cancel(client.task_id)
                        other.cancel(retained.value.task_id)
                        for reader in readers:
                            with pytest.raises(NotCompleted):
                                reader.result(timeout=WAIT)


def test_an_unrepresentable_stop_budget_keeps_the_real_task_pending(monkeypatch):
    attempted = []
    with _paused_stop() as (platform, raw, client, result, release):
        actual_cancel = platform._handler.on_cancel_task

        async def observed_cancel(params, context):
            attempted.append(params.id)
            return await actual_cancel(params, context)

        previous = raw.timeout
        with monkeypatch.context() as outside:
            outside.setattr(platform._handler, "on_cancel_task", observed_cancel)
            try:
                raw.timeout = threading.TIMEOUT_MAX + 1
                pending = client.stop()
                assert pending.task_id == client.task_id and pending.state == "unknown"
                assert client.stop_pending
                assert _task_state(platform, client.task_id) == "TASK_STATE_INPUT_REQUIRED"
                release.set()
                with pytest.raises(NotCompleted) as ended:
                    result.result(timeout=WAIT)
                assert ended.value.code == "interrupted"
                assert ended.value.outcome.get("stop_requested") is True
                assert ended.value.outcome.get("cancel_confirmed") is False
                assert attempted == []
            finally:
                raw.timeout = previous
            stopped = client.stop()
            assert stopped.task_id == client.task_id and stopped.state == "canceled"
            assert attempted == [client.task_id]
            assert _task_state(platform, client.task_id) == "TASK_STATE_CANCELED"


def test_global_stop_before_task_creation_cancels_the_later_identified_task_once(monkeypatch):
    import asyncio
    from contextlib import aclosing

    request_arrived, creation_released = threading.Event(), threading.Event()
    attempted = []
    next_agent = "orrery.next"
    scripts = {AGENT: Script(pause=Pause("input", "late-owned", "Choose a record.")),
               next_agent: Script(answer_text="The next workflow is independent.")}
    with FakePlatform(scripts) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"),
                        agents=[AGENT, next_agent], timeout=WAIT) as raw:
            client = AgentClient(raw, person="user:member", organization=None)
            actual_stream = platform._handler.on_message_send_stream
            actual_cancel = platform._handler.on_cancel_task

            async def delayed_creation(params, context):
                request_arrived.set()
                assert await asyncio.to_thread(creation_released.wait, WAIT), "Task creation was not released"
                async with aclosing(actual_stream(params, context)) as stream:
                    async for event in stream:
                        yield event

            async def observed_cancel(params, context):
                attempted.append(params.id)
                return await actual_cancel(params, context)

            with monkeypatch.context() as outside:
                outside.setattr(platform._handler, "on_message_send_stream", delayed_creation)
                outside.setattr(platform._handler, "on_cancel_task", observed_cancel)
                with ThreadPoolExecutor(max_workers=1) as workers:
                    reader = workers.submit(client.run, AGENT, "The first Task has not been created.")
                    try:
                        assert request_arrived.wait(WAIT)
                        assert client.task_id is None and platform.calls == []
                        assert AgentClient.stop_all() == []
                        assert attempted == []
                        creation_released.set()
                        with pytest.raises(NotCompleted) as ended:
                            reader.result(timeout=WAIT)
                        task_id = client.task_id
                        assert task_id and ended.value.task_id == task_id and ended.value.code == "stopped"
                        assert _task_state(platform, task_id) == "TASK_STATE_CANCELED"
                        assert not client.stop_pending and client.stop().state == "canceled"
                        assert attempted == [task_id]
                        next_client = AgentClient(raw, person="user:member", organization=None)
                        result = next_client.run(next_agent, "A new workflow after the global operation.")
                        assert result.answer_text == "The next workflow is independent."
                        assert result.task_id != task_id and not next_client.stop_pending
                        assert attempted == [task_id] and len(platform.calls) == 2
                    finally:
                        creation_released.set()
                        raw.cancel_all()
                        with pytest.raises(NotCompleted):
                            reader.result(timeout=WAIT)

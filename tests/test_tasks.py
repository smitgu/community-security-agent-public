"""Named Tasks use the real SDK peer; local tools keep their exact live Run."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextvars
import json
import threading
from urllib.parse import quote

import httpx
import pytest

from agent_backend_switch import namespace as ns
from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
from agent_backend_switch.outcomes import NotCompleted, Pause
from agent_backend_switch.tasks import TaskClient
from conftest import WAIT
from risk_triage import llm as llm_module


AGENT = "orrery.chat"


def client_class():
    assert hasattr(llm_module, "AgentClient"), "Orrery must call named Tasks through AgentClient"
    return llm_module.AgentClient


def task(platform, task_id, agent=AGENT):
    """Read the peer's actual retained Task over its public HTTP transport."""
    response = httpx.get(platform.base_url + "/a2a/v1/" + quote(agent, safe="") + "/tasks/" + quote(task_id, safe=""),
        headers={"Authorization": "Bearer " + platform.token("member"),
                                         "A2A-Version": "1.0"}, timeout=10)
    assert response.status_code == 200, response.text
    return response.json()


def keys(value):
    if isinstance(value, dict):
        return set(value).union(*(keys(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(keys(item) for item in value))
    return set()


def test_requests_carry_no_agent_configuration():
    wrapper = client_class()
    with FakePlatform({AGENT: Script(answer_json={"answer": "Read."})}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = wrapper(raw, person="user:member", organization="kairos-pay")
            result = client.run(AGENT, text="Read the shared advisory.", data={"collections": ["shared"], "graph": "g"})
            assert result.answer_json == {"answer": "Read."}
            observed = task(platform, result.task_id)
            assert observed["history"], "the SDK peer must retain the actual incoming message"
            message = observed["history"][0]
            assert not ({"system_prompt", "enabled_tools_override", "max_iterations", "max_tokens", "planning"}
                        & keys(message))
            data = [part["data"] for part in message["parts"] if "data" in part]
            assert data == [{"collections": ["shared"], "graph": "g"}]
            assert platform.calls[0]["tenant"] == AGENT


def test_review_round_is_a_new_task_in_the_same_context():
    wrapper = client_class()
    from risk_triage.agent import Agent

    with FakePlatform({AGENT: Script(answer_json={"answer": "first"})}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = wrapper(raw, person="user:member", organization="kairos-pay")

            def review(answer):
                if answer["answer"] == "first":
                    platform.agents[AGENT] = Script(answer_json={"answer": "checked"})
                    return ["Read the cited record before deciding."]
                return []

            result = Agent(client, AGENT, data={"graph": "g"}).run("Question.", review=review)
            assert result["final"] == {"answer": "checked"} and result["reviews"] == 1
            assert len(platform.calls) == 2
            first, second = platform.calls
            assert first["task_id"] != second["task_id"]
            assert first["context_id"] and first["context_id"] == second["context_id"] == result["context_id"]
            assert result["session"] == result["context_id"]  # the peer deliberately uses its context as session


def test_a_paused_task_keeps_its_handle_and_follows_with_progress():
    wrapper = client_class()
    from risk_triage.agent import Agent, Tool
    from risk_triage.task_handles import HANDLES

    waiting, resume = threading.Event(), threading.Event()
    events, calls = [], []
    actor_context = contextvars.ContextVar("aw12_actor_context", default="outside")

    def read(context, name: str):
        calls.append((context, name, actor_context.get()))
        return {"read": name}

    def event(kind, value):
        events.append((kind, value))
        if kind == "wait":
            waiting.set()
            assert resume.wait(WAIT), "the controlled peer did not continue"

    pause = Pause("approval", "decision", "Read the selected record", url="https://agent.example/decision")
    with FakePlatform({AGENT: Script(pause=pause, answer_json={"answer": "done"})}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            client = wrapper(raw, person="user:member", organization="kairos-pay")
            agent = Agent(client, AGENT, [Tool("read", "Read a record.", read)], "task-context", on_event=event)

            def run():
                actor_context.set("member-context")
                return agent.run("Read the record.")

            with ThreadPoolExecutor(max_workers=1) as workers:
                result = workers.submit(run)
                try:
                    assert waiting.wait(WAIT), "the actual Task did not reach its pause"
                    sent = platform.calls[0]
                    handle = sent["metadata"][ns.uri("task-handle")]["handle"]
                    value = HANDLES.call({ns.meta_key("task-handle"): {"handle": handle}}, "user:member",
                        "read", {"name": "record-1"}, invoke=lambda run, name, args: run.call(name, args))
                    assert json.loads(value) == {"read": "record-1"}
                    assert calls == [("task-context", "record-1", "member-context")]
                    notice = next(value for kind, value in events if kind == "wait")
                    assert notice["thought"] == ("Orrery is waiting for your decision in the agent backend. "
                        "Read the selected record. Orrery continues once you decide.")
                    assert notice["url"] == pause.url
                    # The outside peer now accepts the same Task's continuation.
                    platform.agents[AGENT] = Script(answer_json={"answer": "done"}, progress=(
                        {"seq": 1, "kind": "tool_start", "tool": "universal_search"},
                        {"seq": 2, "kind": "tool_end", "tool": "universal_search", "ok": True,
                         "input": {"query": "record"}, "output": {"hits": [{"id": "record-1"}]}},))
                    resume.set()
                    answer = result.result(timeout=WAIT)
                    assert answer["final"] == {"answer": "done"}
                    assert answer["calls"] == {"read": 1, "universal_search": 1}
                    assert len(platform.calls) == 2
                    assert platform.calls[0]["task_id"] == platform.calls[1]["task_id"]
                    assert any(kind == "wait-over" for kind, _ in events)
                    assert any(kind == "observation" and value["tool"] == "universal_search" for kind, value in events)
                    with pytest.raises(ValueError, match="ended"):
                        HANDLES.call({ns.meta_key("task-handle"): {"handle": handle}}, "user:member", "read", {},
                            invoke=lambda run, name, args: run.call(name, args))
                finally:
                    resume.set()
                    if not result.done():
                        client.stop()


def test_stop_ends_only_this_clients_task_in_the_same_person_context():
    wrapper = client_class()
    from risk_triage.agent import Agent

    first_wait, second_wait = threading.Event(), threading.Event()
    first_resume, second_resume = threading.Event(), threading.Event()

    def on_wait(event, release):
        def report(kind, value):
            if kind == "wait":
                event.set()
                assert release.wait(WAIT), "the controlled Task was not released"
        return report

    with FakePlatform({AGENT: Script(answer_json={"answer": "kept"}, pause=Pause("input", "input", "Choose a record"))}) as platform:
        with TaskClient(platform.base_url, lambda: platform.token("member"), agents=[AGENT]) as raw:
            first = wrapper(raw, person="user:member", organization="kairos-pay")
            second = wrapper(raw, person="user:member", organization="kairos-pay")
            with ThreadPoolExecutor(max_workers=2) as workers:
                a = workers.submit(Agent(first, AGENT, on_event=on_wait(first_wait, first_resume)).run, "First question.")
                b = workers.submit(Agent(second, AGENT, on_event=on_wait(second_wait, second_resume)).run, "Second question.")
                try:
                    assert first_wait.wait(WAIT) and second_wait.wait(WAIT)
                    assert len(platform.calls) == 2
                    stopped = first.stop()
                    assert stopped is not None and stopped.state == "canceled"
                    other = next(call["task_id"] for call in platform.calls if call["task_id"] != stopped.task_id)
                    observed = task(platform, other)
                    assert observed["status"]["state"] == "TASK_STATE_INPUT_REQUIRED"
                    first_resume.set()
                    with pytest.raises(NotCompleted) as ended:
                        a.result(timeout=WAIT)
                    assert ended.value.code == "stopped"
                    platform.agents[AGENT] = Script(answer_json={"answer": "kept"})
                    second_resume.set()
                    assert b.result(timeout=WAIT)["final"] == {"answer": "kept"}
                finally:
                    first_resume.set()
                    second_resume.set()
                    if not a.done():
                        first.stop()
                    if not b.done():
                        second.stop()


def test_outcome_wording_uses_the_typed_code_without_parsing_the_detail():
    client_class()
    from risk_triage import wording

    first = NotCompleted("model_not_allowed", detail="A translated explanation mentioning session_busy.")
    second = NotCompleted("model_not_allowed", detail="Another translated explanation.")
    assert wording.sentence(first) == wording.sentence(second)
    assert "model" in wording.sentence(first).lower()
    assert wording.sentence(NotCompleted("session_busy")) != wording.sentence(first)

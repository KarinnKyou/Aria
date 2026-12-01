
import json

from fastapi.testclient import TestClient

from src.backend import main
from src.backend.events import EventBus
from src.backend.state import STATES, Machine, Session

client = TestClient(main.app)


def test_states_are_the_three_semantic_states():
    assert STATES == ("idle", "thinking", "speaking")


def test_normal_turn_cycles_through_three_states():
    m = Machine()
    assert m.user_input("hello") == ["start_turn"]
    assert m.state == "thinking"
    assert m.text_done() == ["speak"]
    assert m.state == "speaking"
    assert m.speech_done() == ["stop_audio"]
    assert m.state == "idle"


def test_new_input_stops_audio_while_speaking():
    m = Machine()
    m.user_input("one")
    m.text_done()
    effects = m.user_input("two")
    assert effects == ["stop_audio", "start_turn"]
    assert m.state == "thinking"


def test_idle_completion_announces_exactly_once():
    m = Machine()
    assert m.task_done("t1") == ["speak_notice"]
    assert m.state == "speaking"
    assert m.pending_notices == []
    assert m.speech_done() == ["stop_audio"]
    assert m.state == "idle"


def test_completion_while_speaking_queues_an_extra_notice():
    m = Machine()
    m.user_input("hi")
    m.text_done()
    assert m.state == "speaking"

    assert m.task_done("t1") == ["enqueue_notice"]
    assert m.speech_done() == ["speak_notice"]
    assert m.pending_notices == []
    assert m.state == "speaking"
    assert m.speech_done() == ["stop_audio"]
    assert m.state == "idle"


def test_turn_failed_returns_to_idle_without_an_error_state():
    m = Machine()
    assert m.turn_failed() == []
    assert m.state == "idle"

    m.user_input("hello")
    assert m.turn_failed() == ["report_error"]
    assert m.state == "idle"


def test_dispatch_publishes_aria_state_only_on_change():
    bus = EventBus()
    session = Session(bus=bus)

    session.dispatch("user_input", "hello")
    assert session.state == "thinking"
    assert [m[1] for m in bus._log] == ["aria.state"]
    assert bus._log[0][2]["state"] == "thinking"

    session.dispatch("text_done")
    assert session.state == "speaking"
    assert len(bus._log) == 2


def test_dispatch_without_transition_does_not_publish():
    bus = EventBus()
    session = Session(bus=bus)
    session.dispatch("speech_done")
    assert session.state == "idle"
    assert len(bus._log) == 0


def test_state_endpoint_matches_session():
    client.post("/probe/event", json={"action": "user_input", "text": "hi"})
    body = client.get("/state").json()
    assert body["state"] == "thinking"
    assert set(body) == {"state", "since", "reason"}
    assert body["state"] in STATES


def test_probe_rejects_unknown_action_and_missing_argument():
    assert client.post("/probe/event", json={"action": "explode"}).status_code == 400
    assert client.post("/probe/event", json={"action": "task_done"}).status_code == 422



def test_events_streams_state_snapshot_on_connect():
    with client.stream("GET", "/events") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        lines = []
        for line in r.iter_lines():
            lines.append(line)
            if line == "":
                break

    fields = dict(
        line.split(": ", 1) for line in lines if line and not line.startswith(":")
    )
    assert fields["event"] == "aria.state"
    assert json.loads(fields["data"])["state"] == "idle"


def test_events_replays_after_last_event_id():
    client.post("/probe/event", json={"action": "user_input", "text": "hi"})
    client.post("/probe/event", json={"action": "text_done"})

    with client.stream("GET", "/events", headers={"Last-Event-ID": "1"}) as r:
        lines = []
        for line in r.iter_lines():
            lines.append(line)
            if line == "":
                break

    fields = dict(
        line.split(": ", 1) for line in lines if line and not line.startswith(":")
    )
    assert fields["id"] == "2"
    assert json.loads(fields["data"])["state"] == "speaking"

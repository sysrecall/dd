import json

from dd.opencode_client import (extract_json_object, parse_events,
                                permission_rejections_from_events,
                                text_from_events)

NDJSON = "\n".join([
    json.dumps({"type": "step_start"}),
    json.dumps({"type": "text", "part": {"text": '{"keep": true, '}}),
    json.dumps({"type": "text", "part": {"text": '"reason": "x"}'}}),
    json.dumps({"type": "tool_use", "part": {"state": {"status": "error"}}}),
    json.dumps({"type": "error", "error": {"message": "boom"}}),
    "not json at all",
    json.dumps({"type": "step_finish"}),
])


def test_parse_events_skips_garbage():
    events = parse_events(NDJSON)
    assert len(events) == 6
    assert events[0]["type"] == "step_start"


def test_text_assembles_from_parts():
    text = text_from_events(parse_events(NDJSON))
    assert text == '{"keep": true, "reason": "x"}'


def test_permission_rejection_detected():
    rejections = permission_rejections_from_events(parse_events(NDJSON))
    assert len(rejections) == 1


def test_extract_json_object_handles_fence():
    assert extract_json_object('```json\n{"keep": false}\n```') == {"keep": False}
    assert extract_json_object("no json here") is None

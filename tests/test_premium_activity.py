import json

from services.premium_video.activity import activity_label, activity_steps


def _line(event_type: str, **data) -> str:
    return json.dumps({"type": event_type, "data": data}, ensure_ascii=False)


def test_pending_tool_is_the_live_status():
    log = "\n".join([
        _line("turn/start", turn=2),
        _line("tool/call", turn=2, name="read_text_file"),
    ])
    assert activity_label(log) == "正在读资料"


def test_finished_tool_returns_to_thinking():
    log = "\n".join([
        _line("tool/call", turn=2, name="read_text_file"),
        _line("tool/result", turn=2, name="read_text_file"),
    ])
    assert activity_label(log) == ""


def test_command_and_its_output_stay_in_the_turn():
    command = "Get-ChildItem material"
    output = "drafts\nmaterial\nskills"
    log = "\n".join([
        _line("turn/start", turn=3),
        _line("assistant/message", turn=3, message={
            "role": "assistant",
            "content": [{
                "type": "tool-call",
                "id": "c1",
                "name": "pwsh",
                "arguments": json.dumps({"command": command}),
            }],
        }),
        _line("tool/call", turn=3, name="pwsh", callId="c1", arguments=json.dumps({"command": command})),
        _line("tool/result", turn=3, message={
            "toolCallId": "c1",
            "isError": False,
            "content": [{"type": "text", "text": output}],
        }),
    ])
    steps = activity_steps(log)
    assert len(steps) == 1
    assert steps[0]["state"] == "done"
    assert steps[0]["title"] == "已执行命令"
    assert steps[0]["input"] == command
    assert steps[0]["output"] == output
    assert activity_label(log) == ""


def test_running_command_shows_the_command_before_it_finishes():
    command = "Get-Content drafts\\plan.json"
    log = "\n".join([
        _line("turn/start", turn=4),
        _line("tool/call", turn=4, name="pwsh", callId="c2", arguments=json.dumps({"command": command})),
    ])
    steps = activity_steps(log)
    assert steps[0]["state"] == "running"
    assert steps[0]["title"] == "正在执行命令"
    assert steps[0]["input"] == command
    assert steps[0]["output"] == ""
    assert activity_label(log) == "正在执行命令"


def test_failed_command_keeps_the_error_output():
    log = "\n".join([
        _line("tool/call", turn=1, name="read_text_file", callId="c3", arguments=json.dumps({"path": "material/missing.txt"})),
        _line("tool/result", turn=1, message={
            "toolCallId": "c3",
            "isError": True,
            "content": [{"type": "text", "text": "没有这个文件"}],
        }),
    ])
    steps = activity_steps(log)
    assert steps[0]["title"] == "已读资料失败"
    assert steps[0]["state"] == "error"
    assert steps[0]["input"] == "material/missing.txt"
    assert steps[0]["output"] == "没有这个文件"


def test_reply_tool_is_not_repeated_as_a_command():
    log = "\n".join([
        _line("tool/call", turn=1, name="reply_to_user", callId="c4", arguments=json.dumps({"text": "好"})),
        _line("tool/result", turn=1, message={"toolCallId": "c4", "content": [{"type": "text", "text": "好"}]}),
    ])
    assert activity_steps(log) == []


def test_new_turn_ignores_an_older_tool():
    log = "\n".join([
        _line("tool/call", turn=1, name="pwsh"),
        _line("turn/start", turn=2),
    ])
    assert activity_label(log) == ""

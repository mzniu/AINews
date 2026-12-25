import json

from services.premium_video.director_reply import (
    _extract_reply_from_tool_arguments,
    reply_from_session_log,
)


def test_reply_extracted_from_pwsh_set_content_tool_call():
    args = json.dumps(
        {
            "command": 'Set-Content -Path drafts/reply.txt -Value "我是这条任务的导演，负责口播、镜头和出片。"',
        },
        ensure_ascii=False,
    )
    assert "导演" in _extract_reply_from_tool_arguments(args)


def test_reply_ignores_the_following_shell_lines():
    command = (
        "Set-Content -Path 'drafts\\reply.txt' -Value '能，我现在就能帮你做口播视频。' -Encoding UTF8\n"
        "Set-Content -Path 'drafts\\actions.json' -Value '{\"actions\": []}' -Encoding UTF8\n"
        "Get-Content 'drafts\\reply.txt'"
    )
    assert _extract_reply_from_tool_arguments(json.dumps({"command": command}, ensure_ascii=False)) == "能，我现在就能帮你做口播视频。"


def test_reply_extracted_with_encoding_flag():
    args = json.dumps(
        {
            "command": "Set-Content -Encoding utf8 drafts/reply.txt -Value '已按 6 张配图重做了计划。'",
        },
        ensure_ascii=False,
    )
    assert "配图" in _extract_reply_from_tool_arguments(args)


def test_reply_from_session_prefers_shell_write_over_tool_only_assistant():
    log = "\n".join(
        [
            json.dumps(
                {
                    "type": "assistant/message",
                    "data": {
                        "message": {
                            "content": [
                                {"type": "reasoning", "text": "internal"},
                                {
                                    "type": "tool-call",
                                    "name": "pwsh",
                                    "arguments": json.dumps(
                                        {
                                            "command": 'Set-Content drafts/reply.txt "你好，我是导演。"',
                                        },
                                        ensure_ascii=False,
                                    ),
                                },
                            ]
                        }
                    },
                },
                ensure_ascii=False,
            ),
        ]
    )
    assert reply_from_session_log(log) == "你好，我是导演。"


def test_failed_shell_probe_does_not_hide_the_later_reply():
    log = "\n".join(
        [
            json.dumps(
                {
                    "type": "tool/call",
                    "data": {
                        "turn": 8,
                        "callId": "probe",
                        "name": "pwsh",
                        "arguments": json.dumps(
                            {"command": "Set-Content -Path 'drafts\\reply.txt' -Value 'test' -Encoding UTF8"}
                        ),
                    },
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "type": "tool/result",
                    "data": {
                        "turn": 8,
                        "callId": "probe",
                        "message": {"isError": True, "toolCallId": "probe"},
                        "error": {"code": "NO_BACKEND"},
                    },
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "type": "assistant/message",
                    "data": {
                        "turn": 9,
                        "message": {"content": [{"type": "text", "text": "继续。工具这轮还是没通。"}]},
                    },
                },
                ensure_ascii=False,
            ),
        ]
    )
    assert reply_from_session_log(log) == "继续。工具这轮还是没通。"


def test_reply_from_reply_to_user_tool_call():
    args = json.dumps({"text": "你好，我是导演。"}, ensure_ascii=False)
    log = "\n".join(
        [
            json.dumps(
                {
                    "type": "assistant/message",
                    "data": {
                        "message": {
                            "content": [
                                {
                                    "type": "tool-call",
                                    "name": "reply_to_user",
                                    "arguments": args,
                                }
                            ]
                        }
                    },
                },
                ensure_ascii=False,
            ),
        ]
    )
    assert reply_from_session_log(log) == "你好，我是导演。"

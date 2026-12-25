"""Publish browser dialog guard for WeChat comment-hub noise alerts."""
from services.publishing.human_interaction import should_auto_dismiss_publish_dialog


def test_dismisses_wechat_broken_inline_image_alert():
    message = (
        "Resource error\n"
        "Failed to load: data:image/png;base64,4p2M\n"
        "at data:image/png;base64,4p2M"
    )
    assert should_auto_dismiss_publish_dialog(message, "alert") is True


def test_does_not_dismiss_unrelated_alert():
    assert should_auto_dismiss_publish_dialog("登录已过期", "alert") is False


def test_does_not_dismiss_confirm_dialog():
    message = "Resource error\nFailed to load: data:image/png;base64,abc"
    assert should_auto_dismiss_publish_dialog(message, "confirm") is False
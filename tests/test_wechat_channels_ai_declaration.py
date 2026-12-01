from services.publishing.adapters.wechat_channels_form import declare_wechat_ai_generated


class _Locator:
    def __init__(self, page, label):
        self.page = page
        self.label = label

    @property
    def first(self):
        return self

    def click(self, timeout=0):
        self.page.clicks.append(self.label)
        if self.label not in self.page.present:
            raise RuntimeError("missing")


class _Page:
    def __init__(self, present):
        self.present = present
        self.clicks = []

    def get_by_text(self, label, exact=False):
        return _Locator(self, label)


def test_clicks_the_first_label_that_exists():
    page = _Page({"内容由 AI 生成"})
    assert declare_wechat_ai_generated(page, timeout_ms=1000) is True
    assert page.clicks == ["内容由AI生成", "内容由 AI 生成"]


def test_missing_button_returns_false():
    page = _Page(set())
    assert declare_wechat_ai_generated(page, timeout_ms=1000) is False
"""Editorial assessment of a fetched story from the material available in the library."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

EDITORIAL_SCHEMA = "editorial-fit-v1"
EDITORIAL_EXCERPT_LIMIT = 2_500

ANGLE_LABELS = {
    "technical_result": "技术结果",
    "product_availability": "产品动态",
    "person_opinion": "人物观点",
    "practical_tutorial": "实用教程",
    "unexpected_event": "意外事件或续更",
}

_SENTENCE_END = re.compile(r"[。!?！？；;\n]+|(?<=\.)\s+")
_CLAUSE_END = re.compile(r"[,，](?!\d)")
_NAME_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Z][A-Za-z0-9-]{2,}(?![A-Za-z0-9])")
_GENERIC_NAME_TOKENS = frozenset({
    "agent", "and", "api", "arr", "ceo", "cpu", "dau", "for", "gpu", "llm", "model", "sdk",
    "sota", "the", "token", "tokens", "with",
})
_UNCONFIRMED = re.compile(
    r"网传|传闻|据传|疑似|社交媒体传出|未经证实|未获证实|尚未证实|没有证实|暂无.{0,8}(?:验证|证据|确认)"
    r"|推测|推算|号称|宣称|爆料|或连发|或将(?:发布|推出|开放|上线)|消息人士称|援引知情人士"
    r"|rumou?red|unconfirmed|alleged(?:ly)?|reportedly|speculat",
    re.I,
)
_PENDING = re.compile(
    r"尚未|仍未|未能|未公布|未公开|未提供|未发布|并未|没有|暂无|计划|有望|目标是|预计|仅提及|等方向"
    r"|(?:可能|即将|拟)(?:于.{0,12})?(?:推出|发布|上线|开放)"
    r"|\b(?:not yet|no evidence|no data|without evidence|aims to|plans to|intends to|expected to)\b",
    re.I,
)
_BACKGROUND = re.compile(
    r"^(?:作为(?:历史|行业)?背景|(?:历史|行业)?背景\s*:|此前(?:另一家|竞争对手))"
    r"|^(?:for context|by way of background|as background)\b",
    re.I,
)
_ABSOLUTE = re.compile(
    r"全球最强|世界最强|世界第一|全面碾压|完胜|史诗级|彻底取代|根治|治愈癌症|SOTA"
    r"|world.s (?:best|first)|guaranteed|cures? cancer",
    re.I,
)
_DIRECTION = re.compile(
    r"下降|下跌|降低|减少|提升|提高|提速|节省|缩短|翻倍|翻番|上升|增长|飙升|暴降|暴涨"
    r"|(?:增|升|降|涨)(?:至|到)|达到(?:此前|原来|基准)的"
    r"|\b(?:reduc|decreas|increas|improv|sav|cut|fell|lower|faster|sped)[a-z]*\b",
    re.I,
)
_METRIC = re.compile(
    r"(?<![.\dA-Za-z])\d+(?:\.\d+)?\s*(?:%|×|倍|毫秒|秒|分钟|小时|(?:x|ms|fps|[KMG]B|percent)(?![A-Za-z]))"
    r"|[一二三四五六七八九十]成",
    re.I,
)
_MEASURED_OBJECT = re.compile(
    r"延迟|耗时|速度|吞吐|成本|开销|用量|消耗|占用|功耗|停机|准确率|错误率|成功率|覆盖率|内存|流量|请求|得分"
    r"|(?<![A-Za-z])(?:CPU|GPU|tokens?|runtime|latency|response time|throughput|costs?|memory|power|errors?|accuracy|downtime)(?![A-Za-z])",
    re.I,
)
_CONCRETE_RESULT = re.compile(
    r"(?:清除|识别|复现|消除|发现|修复|验证了).{0,12}(?:细胞|缺陷|信号|错误|机制|现象|异常|故障)"
    r"|(?:全程|迁移期间).{0,8}(?:未停机|零停机|零中断)|不中断服务"
    r"|(?<![A-Za-z])Lean[34]?\s*验证通过|形式化(?:证明|验证)通过"
    r"|\b(?:without (?:an? )?(?:outage|downtime)|eliminated (?:an? )?outage)\b",
    re.I,
)
_METHOD = re.compile(
    r"基准(?:测试|图|数据)|对照实验|实验室验证|实验结果|研究发现|测量结果|评测报告|内部调研显示|实测.{0,10}(?:数据显示|结果)"
    r"|\b(?:benchmark(?:s| results)?|controlled trial|lab results|in vitro|evaluation report)\b",
    re.I,
)
_RESEARCH_STAGE = re.compile(
    r"细胞实验|体外(?:实验|研究)?|实验室|动物实验|临床前|临床试验|\b(?:in vitro|preclinical|clinical trial)\b",
    re.I,
)
_MEDICAL = re.compile(r"耐药|癌细胞|肿瘤|疗效|疗法|治愈|CAR-T|\b(?:tumou?r|cancer|therapy)\b", re.I)
_ROUNDUP = re.compile(
    r"新闻(?:日报|周报|汇总)|(?:AI|科技)\s*(?:日报|周报)|一周(?:热点|盘点)|多条快讯"
    r"|\b(?:news roundup|daily briefing)\b",
    re.I,
)
_MULTI_STORY_HEADLINE = re.compile(
    r"[;；]\s*(?:另据|另一(?:家|个|组|团队|公司)|[A-Z][A-Z0-9-]{2,}\s*(?:将|推出|发布|宣布|回应|计划))"
)
_QUOTA_ABUSE = re.compile(
    r"(?:绕过|规避|突破).{0,10}(?:额度|限额|配额|账单|用量限制)|不扣.{0,8}额度|无限(?:刷|薅)"
    r"|\b(?:bypass|evade)(?:ing)?\b.{0,35}\b(?:usage limits?|rate limits?|quotas?|billing)\b",
    re.I,
)

_TUTORIAL = re.compile(r"教程|指南|手把手|\b(?:tutorial|walkthrough|guide|hands.on)\b", re.I)
_FOLLOWABLE = re.compile(
    r"步骤|示例|演示|实操|搭建|部署|配置|接入|安装|复现|授课|跟着操作"
    r"|\b(?:step.by.step|runnable examples?|demo|deploy|deployment|build|configure|install|example code)\b",
    re.I,
)
_OPEN_RELEASE = (
    r"(?:正式|宣布|现已|已经|首次|率先|官方|团队|公司|GitHub)\s*开源"
    r"|开源(?:了|一款|一套|旗下|其(?:代码|模型|权重))"
    r"|(?:模型|工具|代码|项目|权重|框架|数据集|脚本|定理)\s*(?:正式|已|首次)?开源(?=$|[:(]|仅|了|并|后|至今)"
    r"|\b(?:open[- ]sourced|open[- ]sources|(?:is|are|goes?|now) open[- ]source)\b"
)
_ACCESS_ACTION = re.compile(
    _OPEN_RELEASE
    + r"|开放(?:下载|申请|使用|访问|注册)|内测|公测|免费(?:使用|下载|试用)|可(?:下载|试用|申请|运行)|仅限|仅面向"
    r"|申请(?:入口|试用)|候补名单|\b(?:now available|early access|public beta|private beta|waitlist)\b",
    re.I,
)
_ACCESS_DETAIL = re.compile(
    r"研究人员|开发者|用户|企业|机构|GitHub|项目仓库|代码仓库|单卡|显卡|本地运行|协议|许可证|候补名单|申请"
    r"|\b(?:researchers?|developers?|users?|organizations?|repository|license|local(?:ly)?|waitlist)\b",
    re.I,
)
_RESTRICTED = re.compile(r"仅限|仅面向|受邀|限量内测|小范围内测|\b(?:invite.only|limited access|private beta)\b", re.I)
_LAUNCH = re.compile(
    _OPEN_RELEASE
    + r"|(?<!最终)(?:发布|推出|上线|开放).{0,26}?(?:模型|工具|教程|服务|功能|试用|智能体|文档|代码|SDK)"
    r"(?!前|之前|以来|的(?:训练|测试|效果|表现|历史))"
    r"|(?:模型|服务|功能|工具|智能体)\s*(?:已|正式|刚刚)?(?:发布|上线|开启内测|停运)(?!前|后|以来|仅)"
    r"|\b(?:launches?|launched|releases?|released|announces?|announced)\b.{1,55}"
    r"\b(?:model|tool|tutorial|service|feature|agent|SDK)\b",
    re.I,
)
_FOLLOW_UP = re.compile(
    r"恢复更新|重启(?:服务|更新|测试)|重新更新|复更|(?:时隔|暂停后).{1,18}(?:恢复|更新|回应|重启)"
    r"|\b(?:resumed|returned after|reopened|restored service)\b",
    re.I,
)
_UNUSUAL_EVENT = re.compile(
    r"给.{1,14}打电话|意外来电|突然(?:下架|下线|叫停|撤回|转向)|深夜撤回|"
    r"\b(?:called back|unexpected shutdown|unexpected reversal|rolled back)\b",
    re.I,
)
_RULE_CHANGE = re.compile(
    r"不再强制(?:绑定|开启|启用|使用)|由强制改为可选|达成(?:和解|监管协议)"
    r"|\b(?:reached a settlement|no longer mandatory)\b",
    re.I,
)
_SOURCE_ARTIFACT = re.compile(
    r"官方.{0,10}(?:公告|教程|指南|基准|文档|博客|发布说明|视频)|开发文档|技术博客|"
    r"论文|项目仓库|代码仓库|项目主页|官方.{0,6}原帖|公开数据|"
    r"(?:财报|研究报告)(?:显示|披露|公布|指出|电话会|链接)|(?:公布|披露|发布)(?:了)?(?:.{0,6}的)?(?:财报|研究报告)|"
    r"\b(?:official (?:tutorial|guide|blog|announcement|release notes|docs)|source repository|"
    r"research paper|technical report|release notes|financial statements? (?:show|disclose))\b",
    re.I,
)
_RECORD = re.compile(r"原帖|截图|录音|实测记录|\b(?:screenshot|original post|recording)\b", re.I)
_OPINION = re.compile(
    r"(?:创始人|CEO|制作人|工程师|研究员|作者).{1,32}(?:表示|写道|认为|透露|判断|体验)"
    r"|\b(?:founder|CEO|producer|engineer|researcher)\b.{1,60}\b(?:said|wrote|argued|tested)\b",
    re.I,
)


@dataclass(frozen=True)
class EditorialDimension:
    key: str
    label: str
    score: float
    signals: tuple[str, ...] = ()
    excerpt: str = ""

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "score": self.score,
            "signals": list(self.signals),
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class EditorialFitResult:
    score: float
    angle: str | None
    dimensions: tuple[EditorialDimension, ...]
    verification_risks: tuple[str, ...]
    confidence: str

    def to_dict(self) -> dict:
        return {
            "schema": EDITORIAL_SCHEMA,
            "score": self.score,
            "angle": self.angle,
            "angle_label": ANGLE_LABELS.get(self.angle) if self.angle else None,
            "dimensions": [dimension.to_dict() for dimension in self.dimensions],
            "verification_risks": list(self.verification_risks),
            "confidence": self.confidence,
        }


def _unique_sentences(*parts: str) -> list[str]:
    sentences = {}
    for part in parts:
        normalized = unicodedata.normalize("NFKC", part)
        for fragment in _SENTENCE_END.split(normalized):
            fragment = "".join(ch for ch in fragment if ch.isprintable() or ch.isspace())
            sentence = " ".join(fragment.split())
            if sentence:
                sentences.setdefault(re.sub(r"\s+", "", sentence.casefold()), sentence)
    return list(sentences.values())


def _excerpt(text: str, anchor: re.Match) -> str:
    start = max(0, anchor.start() - 55)
    end = min(len(text), max(anchor.end() + 45, start + 90))
    return f"{'…' if start else ''}{text[start:end]}{'…' if end < len(text) else ''}"


def _positive_clauses(sentences: list[str]) -> list[str]:
    return [
        clause.strip()
        for sentence in sentences
        if not (_UNCONFIRMED.search(sentence) or _BACKGROUND.search(sentence))
        for clause in _CLAUSE_END.split(sentence)
        if clause.strip() and not _PENDING.search(clause)
    ]


def _focused_body(body: list[str], title: str, summary: str) -> list[str]:
    headline_names = {name.casefold() for name in _NAME_TOKEN.findall(title)} - _GENERIC_NAME_TOKENS
    subjects = headline_names & {name.casefold() for name in _NAME_TOKEN.findall(summary)}
    if subjects:
        for index, sentence in enumerate(body):
            if subjects.intersection(name.casefold() for name in _NAME_TOKEN.findall(sentence)):
                return body[index:]
    return body


def _outcome(clauses: list[str]) -> EditorialDimension:
    key, label = "measured_outcome", "具体结果"
    best = EditorialDimension(key, label, 2.5)
    for clause in clauses:
        if _ABSOLUTE.search(clause):
            continue
        direction = _DIRECTION.search(clause)
        metric = _METRIC.search(clause)
        if (
            direction
            and metric
            and abs(direction.start() - metric.start()) <= 36
            and _MEASURED_OBJECT.search(clause)
        ):
            return EditorialDimension(key, label, 10, ("指标、变化与量级",), _excerpt(clause, metric))
        specific = _CONCRETE_RESULT.search(clause)
        if specific and best.score < 8.5:
            best = EditorialDimension(key, label, 8.5, ("明确的实际结果",), _excerpt(clause, specific))
    return best


def _practical(
    clauses: list[str], supporting: list[str], *, launch_headline: bool
) -> tuple[EditorialDimension, str | None]:
    key, label = "practical_value", "实用价值"
    best = EditorialDimension(key, label, 2.5)
    angle = None
    followable = any(_FOLLOWABLE.search(clause) for clause in supporting)
    access_details = any(_ACCESS_DETAIL.search(clause) for clause in supporting)
    for clause in clauses:
        tutorial = _TUTORIAL.search(clause)
        if tutorial and (_FOLLOWABLE.search(clause) or followable):
            if launch_headline:
                return EditorialDimension(key, label, 8.5, ("发布附带可跟做的步骤",), _excerpt(clause, tutorial)), "product_availability"
            return EditorialDimension(key, label, 10, ("有可跟做的任务或步骤",), _excerpt(clause, tutorial)), "practical_tutorial"
        access = _ACCESS_ACTION.search(clause)
        if access:
            detailed = bool(_ACCESS_DETAIL.search(clause)) or access_details
            score = 8.5 if detailed else 6.5
            if score > best.score:
                signal = "有可用渠道或申请范围" if detailed else "提及开放方式"
                best = EditorialDimension(key, label, score, (signal,), _excerpt(clause, access))
                angle = "product_availability"
    return best, angle


def _development(clauses: list[str]) -> tuple[EditorialDimension, str | None]:
    key, label = "news_development", "新闻变化"
    patterns = (
        (_FOLLOW_UP, 9, "有明确的后续进展", "unexpected_event"),
        (_UNUSUAL_EVENT, 8.5, "有具体的反常识事件", "unexpected_event"),
        (_RULE_CHANGE, 8.5, "有明确的规则或使用条件变化", "unexpected_event"),
        (_OPINION, 8, "可归属到具体人物的观点", "person_opinion"),
        (_LAUNCH, 7.5, "有明确的产品或资源变化", "product_availability"),
    )
    for pattern, score, signal, angle in patterns:
        for clause in clauses:
            if match := pattern.search(clause):
                return EditorialDimension(key, label, score, (signal,), _excerpt(clause, match)), angle
    return EditorialDimension(key, label, 2.5), None


def _evidence(clauses: list[str]) -> EditorialDimension:
    key, label = "evidence", "证据线索"
    patterns = (
        (_SOURCE_ARTIFACT, 9, "有可追溯的公开材料"),
        (_METHOD, 8, "有明确的测试或研究线索"),
        (_RECORD, 7, "有可追查的原帖或原始记录"),
        (_OPINION, 5, "有可具名归属的观点"),
    )
    for pattern, score, signal in patterns:
        for clause in clauses:
            if match := pattern.search(clause):
                return EditorialDimension(key, label, score, (signal,), _excerpt(clause, match))
    return EditorialDimension(key, label, 2.5)


def score_editorial_fit(
    *,
    title: str,
    summary: str | None = None,
    content_text: str | None = None,
) -> EditorialFitResult:
    headlines = _unique_sentences(title)
    lead = _unique_sentences(title, summary or "")
    all_sentences = _unique_sentences(title, summary or "", (content_text or "")[:EDITORIAL_EXCERPT_LIMIT])
    # A different named actor may provide background before the lead subject appears.
    sentences = lead + _focused_body(all_sentences[len(lead):], title, summary or "")
    supporting = sentences[len(headlines):]
    clauses = _positive_clauses(sentences)
    outcome = _outcome(clauses)
    practical, practical_angle = _practical(
        clauses,
        _positive_clauses(supporting),
        launch_headline=bool(_LAUNCH.search(title) and not _TUTORIAL.search(title)),
    )
    development, development_angle = _development(clauses)
    evidence = _evidence(clauses)
    angles = (
        (practical.score, practical_angle),
        (outcome.score, "technical_result" if outcome.signals else None),
        (development.score, development_angle),
    )
    strongest, angle = max(angles, key=lambda item: item[0])

    # A strong, supported angle can be sufficient for a short video.
    average = (outcome.score + practical.score + development.score) / 3
    score = 4.0 * strongest + 3.5 * average + 2.5 * evidence.score
    risks = []
    if any(_UNCONFIRMED.search(sentence) for sentence in sentences):
        risks.append("素材含推测或未证实说法，核对原始出处与数字口径")
        if any(_UNCONFIRMED.search(headline) for headline in headlines):
            score = min(score - 8, 55 if evidence.score >= 7 else 45)
            angle = None
        elif evidence.score < 7:
            score = min(score - 8, 45)
        else:
            score -= 5
    if any(_ABSOLUTE.search(sentence) and not _METHOD.search(sentence) for sentence in sentences):
        risks.append("绝对化结论需要核对对比对象、条件和来源")
        if evidence.score < 7:
            score -= 10
    if any(_RESTRICTED.search(sentence) for sentence in sentences):
        risks.append("限范围开放，核对适用对象与申请条件")
    if _ROUNDUP.search(title) or _MULTI_STORY_HEADLINE.search(title):
        risks.append("原稿包含多条新闻，选定主事件后再核对评分依据")
        score = min(score, 55)
        angle = None
    if any(_QUOTA_ABUSE.search(sentence) for sentence in sentences):
        risks.append("涉及绕过用量额度，需核对消息来源与官方规则")
        score = min(score, 45)
    if any(_MEDICAL.search(sentence) for sentence in sentences):
        if any(_RESEARCH_STAGE.search(clause) for clause in clauses):
            risks.append("核对研究阶段和适用范围，保留实验条件")
        else:
            risks.append("医疗相关结论需要研究或临床来源核实")
    confidence = "low" if not supporting else "medium"
    if supporting and evidence.score >= 7:
        confidence = "high"

    return EditorialFitResult(
        score=round(max(0, min(score, 65 if not supporting else 100)), 1),
        angle=angle,
        dimensions=(outcome, practical, development, evidence),
        verification_risks=tuple(risks),
        confidence=confidence,
    )


def resolve_editorial_fit(
    *,
    stored: dict | None,
    title: str,
    summary: str | None,
    content_text: str | None,
) -> dict[str, Any]:
    """Read the current assessment, or calculate it on demand for a legacy article."""
    if (
        isinstance(stored, dict)
        and stored.get("schema") == EDITORIAL_SCHEMA
        and isinstance(stored.get("score"), (int, float))
        and 0 <= stored["score"] <= 100
        and isinstance(stored.get("dimensions"), list)
        and isinstance(stored.get("verification_risks"), list)
    ):
        return stored
    return score_editorial_fit(title=title, summary=summary, content_text=content_text).to_dict()

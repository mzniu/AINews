from services.ingestion.editorial_scorer import score_editorial_fit


def test_official_hands_on_tutorial_scores_for_practical_value_and_evidence():
    result = score_editorial_fit(
        title="Anthropic 发布官方手把手教程，37 分钟搭建 7×24 小时 Agent",
        summary="Claude 团队工程师亲自授课，只用 6 个函数完成工具、子智能体和记忆配置。",
        content_text="官方教程提供完整步骤和代码示例，可跟着操作。",
    ).to_dict()

    dimensions = {item["key"]: item for item in result["dimensions"]}
    assert dimensions["practical_value"]["score"] >= 9
    assert dimensions["evidence"]["score"] >= 8
    assert result["score"] >= 70
    assert result["angle"] == "practical_tutorial"


def test_measured_technical_outcome_scores_above_generic_product_hype():
    measured = score_editorial_fit(
        title="Anthropic 将 Claude 核心 API 从 Python 迁到 Rust，CPU 用量下降 70%",
        summary="官方基准图显示每次请求 CPU 用量约减少七成，迁移过程未停机。",
        content_text="官方公布了按月对比的 CPU 使用曲线。",
    )
    hype = score_editorial_fit(
        title="重磅！AI 技术迎来史诗级大突破，参数高达 20 亿",
        summary="该模型被称为全球最强，具体测试方法和结果尚未公开。",
        content_text="",
    )

    measured_dimensions = {item.key: item.score for item in measured.dimensions}
    assert measured_dimensions["measured_outcome"] >= 8
    assert measured.score > hype.score


def test_news_update_and_verified_research_are_recognized_without_a_numeric_hook():
    result = score_editorial_fit(
        title="CAR-T 疗法清除耐药癌细胞，研究团队完成实验室验证",
        summary="实验室研究发现该疗法可清除耐药的甲状腺癌细胞，为实体瘤治疗研究提供新方向。",
        content_text="研究团队公布了实验结果和适用范围。",
    )

    dimensions = {item.key: item.score for item in result.dimensions}
    assert dimensions["measured_outcome"] >= 7
    assert dimensions["evidence"] >= 8


def test_rumor_and_unverified_superlatives_are_shown_as_verification_risks():
    result = score_editorial_fit(
        title="网传 GPT-6.2 单日跑出 20 亿 Token，号称全球最强",
        summary="博主推测日额度约 1 到 2 亿 token，官方尚未证实。",
        content_text="暂无官方数据或公开测试报告。",
    ).to_dict()

    assert result["verification_risks"]
    assert any("传" in risk or "证实" in risk or "夸大" in risk for risk in result["verification_risks"])


def test_medical_claim_needs_specific_research_evidence_even_when_source_is_official():
    result = score_editorial_fit(
        title="官方宣布 CAR-T 疗法清除耐药癌细胞",
        summary="相关治疗结果需要研究或临床验证。",
        content_text="",
    ).to_dict()

    assert any("医疗相关结论" in risk for risk in result["verification_risks"])


def test_editorial_fit_covers_the_recurring_screenshot_angles():
    cases = [
        (
            "Anthropic 将 Claude API 从 Python 迁到 Rust，CPU 用量下降 70%",
            "官方基准图显示每次请求的 CPU 用量约减少七成。",
            "measured_outcome",
        ),
        (
            "MiniMax 内部王牌模型开启内测",
            "仅面向研究人员申请，部分能力为公司自述。",
            "practical_value",
        ),
        (
            "游戏制作人体验一款 AI 模型后谈自己的判断",
            "制作人冯骥在原帖中表示，AI 工具将改变小团队的开发方式。",
            "evidence",
        ),
        (
            "CellGemma 开源生物模型，CAR-T 研究有新结果",
            "研究团队实验室验证，成功清除耐药癌细胞。",
            "measured_outcome",
        ),
        (
            "Minecraft 官方给老玩家打电话，村民主动喊你回家",
            "游戏周年活动的意外来电引发玩家讨论。",
            "news_development",
        ),
        (
            "时隔一周，饶议科学重新更新",
            "账号恢复更新，公开文章讨论其文化定位。",
            "news_development",
        ),
        (
            "GitHub 开源轻量开发工具，移除中间层",
            "项目仓库提供可运行的代码示例，基准测试显示 Token 用量降低 60%。",
            "practical_value",
        ),
        (
            "Anthropic 官方发布手把手教程，37 分钟搭建 7×24 Agent",
            "Claude 团队工程师授课，只用 6 个函数完成配置。",
            "practical_value",
        ),
        (
            "OpenAI 算力被薅疯，GPT-6.2 单日跑出 20 亿 Token",
            "用户推算额度约 1 到 2 亿 token，官方尚未证实。",
            None,
        ),
    ]

    for title, summary, expected_dimension in cases:
        if expected_dimension is None:
            continue
        result = score_editorial_fit(
            title=title,
            summary=summary,
            content_text="",
        )
        dimension = next(item for item in result.dimensions if item.key == expected_dimension)
        assert dimension.score >= 6.0, title

    uncertain_claim = score_editorial_fit(
        title=cases[-1][0],
        summary=cases[-1][1],
        content_text="",
    )
    assert uncertain_claim.verification_risks
    assert uncertain_claim.score < 45


def test_unrelated_or_negated_words_do_not_create_a_result_or_source():
    result = score_editorial_fit(
        title="重磅 GPT-6.2！公司成立于 2024 年",
        summary="团队计划下降成本。发布文案没有提供基准图，也未公布官方公告或测试结果。",
        content_text="公司介绍中还提到了免费、开源、教程等方向，暂无实际入口。",
    )
    dimensions = {item.key: item.score for item in result.dimensions}
    assert dimensions["measured_outcome"] < 6
    assert dimensions["evidence"] < 6
    assert result.score < 50


def test_short_real_update_keeps_its_angle_and_duplicate_text_cannot_boost_it():
    title = "某团队时隔一周恢复更新"
    summary = "文章截图展示复更首篇的排版。"
    clean = score_editorial_fit(title=title, summary=summary)
    duplicated = score_editorial_fit(title=title, summary=summary, content_text=summary * 50)
    assert clean.angle == "unexpected_event"
    assert clean.score == duplicated.score
    assert clean.confidence == duplicated.confidence


def test_raw_english_official_tutorial_keeps_its_actionable_angle():
    result = score_editorial_fit(
        title="Hands-on tutorial: deploy your first managed agent",
        summary="The official tutorial walks developers through deployment with step-by-step instructions and runnable examples.",
    )
    assert result.angle == "practical_tutorial"
    assert result.score >= 65


def test_news_roundup_does_not_combine_separate_stories_into_one_high_score():
    result = score_editorial_fit(
        title="AI 日报：视频模型上线；智能体平台停止运营；团队发布音乐模型",
        summary="第一条：团队发布官方教程，手把手部署视频工具。第二条：另一家公司完成迁移，CPU 用量下降 70%。",
        content_text="第三条：音乐模型发布，项目仓库可下载。",
    )
    assert result.score <= 55
    assert any("多条" in risk for risk in result.verification_risks)


def test_company_claim_cannot_borrow_evidence_from_unrelated_background():
    result = score_editorial_fit(
        title="某团队宣称攻克世界模型瓶颈",
        summary="成果计划开源，尚未公布数据。另一家厂商发布世界模型，论文附带基准图。",
    )
    assert result.score <= 55
    assert any("未证实" in risk for risk in result.verification_risks)


def test_clean_source_excerpts_and_valid_non_numeric_visual_hook():
    result = score_editorial_fit(
        title="游戏官方给老玩家打电话",
        summary="活动留下\u0002原始录音\u0003。官方公告说明这是一项周年活动。",
    )
    assert result.angle == "unexpected_event"
    assert all("\u0002" not in dim.excerpt and "\u0003" not in dim.excerpt for dim in result.dimensions)


def test_unverified_access_abuse_is_a_review_risk():
    result = score_editorial_fit(
        title="网传某应用可以绕过调用额度",
        summary="论坛消息称可以绕过用量限制，官方尚未证实。",
    )
    assert result.score <= 45
    assert any("额度" in risk for risk in result.verification_risks)


def test_open_source_adjective_is_not_an_access_action():
    result = score_editorial_fit(
        title="开源模型正在改写行业定价",
        summary="开发者在多个开源模型中选择。Open-source models are common in this market.",
    )

    assert result.angle is None
    assert not next(item for item in result.dimensions if item.key == "practical_value").signals


def test_actual_open_source_release_with_a_repository_is_actionable():
    result = score_editorial_fit(
        title="某团队开源轻量开发工具",
        summary="项目仓库提供安装步骤和运行示例。",
    )

    assert result.angle == "product_availability"
    assert next(item for item in result.dimensions if item.key == "practical_value").score >= 8


def test_background_launch_and_generic_financial_statement_do_not_describe_the_story():
    result = score_editorial_fit(
        title="一家 AI 数据服务公司受到调查",
        summary="涉事团队靠人工标注教 AI 审阅合同、分析财报、解决数学问题。",
        content_text="此前竞争对手发布了一份有关跨境交易的报告。两家公司在测试未发布的 AI 模型。",
    )

    assert result.angle is None
    assert not next(item for item in result.dimensions if item.key == "evidence").signals


def test_possible_future_launch_is_not_a_confirmed_product_event():
    result = score_editorial_fit(
        title="AI 行业又有新动向",
        summary="社交媒体传出某团队可能推出新的 AI 模型。",
    )

    assert result.angle is None
    assert any("未证实" in risk for risk in result.verification_risks)


def test_numeric_technical_result_supports_chinese_text_adjacent_to_latin_metric_names():
    result = score_editorial_fit(
        title="迁移后CPU降低70%，接口保持兼容",
        summary="团队发布技术博客展示了迁移前后对照。",
    )

    assert result.angle == "technical_result"
    assert next(item for item in result.dimensions if item.key == "measured_outcome").score == 10


def test_verified_math_result_is_concrete_without_requiring_a_numeric_delta():
    result = score_editorial_fit(
        title="模型交出世纪难题的完整证明，Lean 验证通过",
        summary="研究团队公开验证脚本和对应论文链接。",
    )

    assert result.angle == "technical_result"
    assert next(item for item in result.dimensions if item.key == "measured_outcome").score >= 8


def test_named_story_does_not_score_another_company_in_its_opening_background():
    result = score_editorial_fit(
        title="ExampleDB 完成新一轮融资",
        summary="ExampleDB 宣布获得投资，资金将用于团队扩张。",
        content_text="BenchmarkLab 的工程团队发现了性能瓶颈，CPU 用量下降 70%。"
        "这也是 ExampleDB 关注的市场。该公司完成新一轮融资，计划扩大团队。",
    )

    assert not next(item for item in result.dimensions if item.key == "measured_outcome").signals


def test_policy_reversal_outweighs_the_old_product_launch_it_discusses():
    result = score_editorial_fit(
        title="某平台同意和解，学校搜索将不再强制绑定 AI",
        summary="监管机构指出，平台去年推出 AI 工具前未充分通知学校。",
        content_text="根据和解协议，学校可以自行选择关闭 AI。",
    )

    assert result.angle == "unexpected_event"
    assert "不再强制" in next(item for item in result.dimensions if item.key == "news_development").excerpt


def test_release_angle_stays_primary_when_a_guide_is_a_download_resource():
    result = score_editorial_fit(
        title="Nexon Labs 推出新一代开源决策模型",
        summary="Nexon Labs 提供免费下载和使用示例。",
        content_text="团队还提供模型后训练指南和部署示例。",
    )

    assert result.angle == "product_availability"
    assert next(item for item in result.dimensions if item.key == "practical_value").score >= 8


def test_speed_reaching_multiple_of_previous_is_a_measurable_result():
    result = score_editorial_fit(
        title="新操作工具的响应速度最高达到此前的26倍",
        summary="技术博客公开了测试条件和基准图。",
    )

    assert result.angle == "technical_result"
    assert "26倍" in next(item for item in result.dimensions if item.key == "measured_outcome").excerpt


def test_separate_headline_items_are_capped_even_without_roundup_label():
    result = score_editorial_fit(
        title="甲公司预警下季度存储成本上升；另一团队推出独立相机",
        summary="手机内存成本占比升至 50%。与此同时，另一家公司宣布正式开放相机工具。",
        content_text="团队在官方博客公开了详细上手教程。",
    )

    assert result.score <= 55
    assert any("多条" in risk for risk in result.verification_risks)


def test_a_second_headline_clause_can_explain_the_same_release():
    result = score_editorial_fit(
        title="ExampleDB 正式开源数据库工具；仅面向开发者试用",
        summary="ExampleDB 开放项目仓库和单卡运行示例。",
    )

    assert result.angle == "product_availability"
    assert not any("多条" in risk for risk in result.verification_risks)


def test_uncertain_launch_headline_cannot_take_a_high_score_from_the_previous_benchmark():
    result = score_editorial_fit(
        title="ExampleDB 年底或连发两款模型，新版本也要来了",
        summary="ExampleDB 之前发布的版本在基准测试中延迟降低了 70%。",
        content_text="团队的官方博客详细记录了上次更新。",
    )

    assert result.score <= 55
    assert result.angle is None
    assert any("未证实" in risk for risk in result.verification_risks)

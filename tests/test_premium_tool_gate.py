def test_plan_mode_blocks_narration_and_execute_waits_for_the_stage():
    from services.premium_video.tool_gate import block_reason
    from src.db.models.premium_video import PremiumVideoJob

    job = PremiumVideoJob(stage="plan", mode="plan", status="active", entry_article_id="a")
    assert block_reason(job, "narrate") == "计划模式不执行这一步"
    assert block_reason(job, "open_article") == "计划模式不执行这一步"
    job.mode = "execute"
    assert block_reason(job, "narrate") == "这一阶段还没有同意"
    job.stage = "narration"
    assert block_reason(job, "narrate") == ""
    assert block_reason(job, "render") == "这一阶段还没有同意"

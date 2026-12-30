"""Real cross-device visual draft editing, not a mocked persistence layer."""
from pathlib import Path
import os
from playwright.sync_api import expect


def exercise_visual_draft(page, browser, origin, key, panel, kind):
    media=page.context.request.get(origin+"/api/family/library/media").json()["items"]
    assert len(media)==1
    endpoint=origin+"/api/family/library/media/"+media[0]["id"]+"/visual-draft"
    save=panel.get_by_role("button",name="保存备课草稿",exact=True)
    reload=panel.get_by_role("button",name="读取最新草稿",exact=True)
    approval=panel.get_by_label("我有权使用该家庭"+("图片" if kind=="image" else "视频"),exact=False)
    homework=panel.get_by_role("group",name="课后练习（不同"+("问题" if kind=="image" else "画面")+"）")
    other_answer=homework.get_by_label("干扰选项（不出现在审核描述中）")
    original_answer=other_answer.input_value()
    original_question=panel.get_by_label("理解问题").first.input_value()
    other_answer.fill("")
    packets=[]

    def lost_save(route):
        if route.request.method!="PUT":
            return route.fallback()
        packets.append(route.request.post_data_json)
        response=route.fetch()
        assert response.status==200,response.text()
        assert response.json()["revision"]==1
        route.abort()  # server committed, browser lost response

    page.route(endpoint,lost_save)
    save.click()
    expect(panel.get_by_text("保存结果暂未确认",exact=False)).to_be_visible()
    expect(approval).to_be_disabled()
    assert len(packets)==1
    page.unroute(endpoint,lost_save)
    persisted=page.context.request.get(endpoint).json()
    assert persisted["revision"]==1
    records=persisted["draft"]["reviews" if kind=="image" else "scenes"]
    assert records[-1]["alternate"]=="" and records[0]["question"]==original_question
    assert "confirm_reviewed" not in str(packets) and "base64" not in str(packets)
    assert "receipt" not in str(packets) and "consent" not in str(packets)
    assert original_question not in page.evaluate("JSON.stringify(Object.entries(sessionStorage))")
    save.click()
    expect(panel.get_by_text("私有备课草稿已保存，版本 1。",exact=False)).to_be_visible()
    assert page.context.request.get(endpoint).json()==persisted
    assert not page.context.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]

    other=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
    other.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
    try:
        second=other.new_page();second.set_default_timeout(20000)
        second.goto(origin+"/?mode=family")
        second.get_by_label("家长凭证").fill(key)
        second.get_by_role("button",name="家长登录",exact=True).click()
        second.get_by_role("button",name="我的教材",exact=True).click()
        second.get_by_label("课程来源").select_option("media")
        scope=second.get_by_role("region",name="按原图片编课" if kind=="image" else "按原视频画面编课")
        scope.locator("summary").first.click()
        expect(scope.get_by_text("已恢复私有备课草稿",exact=False)).to_be_visible()
        expect(scope.get_by_label("理解问题").first).to_have_value(original_question)
        expect(scope.get_by_role("img")).to_have_count(0)
        second_approval=scope.get_by_label("我有权使用该家庭"+("图片" if kind=="image" else "视频"),exact=False)
        expect(second_approval).not_to_be_checked();expect(second_approval).to_be_disabled()
        second_other=scope.get_by_role("group",name="课后练习（不同"+("问题" if kind=="image" else "画面")+"）").get_by_label("干扰选项（不出现在审核描述中）")
        expect(second_other).to_have_value("")
        second_other.fill(original_answer)
        scope.get_by_role("button",name="保存备课草稿",exact=True).click()
        expect(scope.get_by_text("私有备课草稿已保存，版本 2。",exact=False)).to_be_visible()
        updated=other.request.get(endpoint).json()
        assert updated["revision"]==2
        assert not other.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]
        assert second.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        qa=os.getenv("SFB_VISUAL_DRAFT_QA")
        if qa:
            scope.scroll_into_view_if_needed()
            second.screenshot(path=str(Path(qa)/(kind+"-draft-mobile.png")))
    finally:
        other.close()

    question=panel.get_by_label("理解问题").first
    question.fill("Stale unsaved draft")
    save.click()
    expect(panel.get_by_text("草稿或原素材版本已变化",exact=False)).to_be_visible()
    expect(question).to_have_value("Stale unsaved draft")
    expect(save).to_be_disabled();expect(approval).to_be_disabled()
    assert page.context.request.get(endpoint).json()==updated
    page.evaluate("window.confirm=()=>false")
    reload.click()
    expect(question).to_have_value("Stale unsaved draft")
    page.evaluate("window.confirm=()=>true")
    reload.click()
    expect(panel.get_by_text("已恢复私有备课草稿",exact=False)).to_be_visible()
    expect(question).to_have_value(original_question)
    expect(other_answer).to_have_value(original_answer)
    expect(panel.get_by_role("img")).to_have_count(0)
    expect(approval).not_to_be_checked();expect(approval).to_be_disabled()
    if kind=="image":
        panel.get_by_role("button",name="查看并核对原图").click()
        expect(panel.get_by_role("img",name="已选家庭原图")).to_be_visible()
    else:
        for group in panel.locator("fieldset").all():
            if group.get_by_role("button",name="提取并核对画面").count():
                group.get_by_role("button",name="提取并核对画面").click()
                expect(group.get_by_role("img",name="提取的原视频画面")).to_be_visible()
    expect(approval).to_be_enabled()
    expect(approval).not_to_be_checked()
    expect(question).to_have_value(original_question)
    expect(other_answer).to_have_value(original_answer)
    assert page.context.request.get(endpoint).json()==updated
    assert not page.context.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]
    print("PASS cross-device visual draft: committed PUT loss, exact retry, incomplete restored, conflict protects input, original re-preview, no approval",flush=True)

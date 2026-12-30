"""Exercise lost queue requests and receipts through the actual family UI.

Each caller uses an isolated PostgreSQL schema, a synthetic source and a real
browser. Only transport faults are injected, never successful job responses.
"""
import re

from playwright.sync_api import expect


def recover_preparation(page, origin, scope, prepare, approval=None, *, source="media", reload_missing=False, changed_field=None):
    root = origin + "/api/family/authoring-jobs"
    post_pattern = re.compile(re.escape(origin + "/api/family/") + r"(?:authoring-jobs|library/media/[^/]+/(?:caption|transcript|scene|image)-authoring-jobs)$")
    status_pattern = re.compile(re.escape(root) + r"/[0-9a-f-]{36}$")
    list_pattern = re.compile(re.escape(root) + r"(?:\?.*)?$")
    sent = []
    focused_lists = []
    fault = {"post": "before", "status": False, "list": False}
    checks = scope.get_by_role("button", name="查询上次备课任务", exact=True)
    pending = scope.get_by_text("本次备课尚未确认", exact=False)
    confirmed = scope.get_by_text("备课任务已确认，列表暂未刷新", exact=False)

    def break_post(route):
        if route.request.method != "POST":
            return route.fallback()
        packet = route.request.post_data_json
        sent.append(packet)
        if fault["post"] == "before":
            route.abort()
        elif fault["post"] == "after":
            response = route.fetch()
            assert response.status == 202
            assert response.json()["id"] == packet["request_id"]
            fault["status"] = fault["list"] = True
            route.abort()
        else:
            raise AssertionError("Unexpected duplicate preparation POST")

    def break_status(route):
        route.abort() if fault["status"] else route.fallback()

    def break_list(route):
        if "?focus=" in route.request.url:
            focused_lists.append(route.request.url)
        if route.request.method == "GET" and fault["list"]:
            route.abort()
        else:
            route.fallback()

    def submit():
        if approval is not None:
            approval.check()
        prepare.click()

    def restore():
        page.reload()
        page.get_by_role("button", name="我的教材", exact=True).click()
        selection=page.get_by_label("课程来源")
        if selection.input_value()!=source:
            selection.select_option(source)

    def locator():
        return page.evaluate("""() => Object.entries(sessionStorage)
          .filter(([k])=>k.startsWith('sfb-source-prepare:'))
          .map(([k,v])=>[k,JSON.parse(v)])""")

    page.route(list_pattern, break_list)
    page.route(status_pattern, break_status)
    page.route(post_pattern, break_post)
    try:
        submit()
        expect(pending).to_contain_text("使用原编号重试")
        expect(checks).to_be_enabled()
        assert len(sent) == 1
        job_id = sent[0]["request_id"]
        saved = locator()
        assert len(saved) == 1 and saved[0][1] == {"id": job_id, "savedRevision": None}
        assert page.context.request.get(root + "/" + job_id).status == 404
        if approval is not None:
            expect(approval).not_to_be_checked()
        fault["post"] = "after"
        if changed_field is not None:
            original=changed_field.input_value()
            changed_field.fill(original+" Again?")
            page.evaluate("window.confirm=()=>false")
            submit()
            expect(checks).to_be_enabled()
            assert len(sent)==1 and locator()==saved
            changed_field.fill(original)
        if reload_missing:
            restore()
            expect(pending).to_contain_text("使用原编号重试")
            page.get_by_label("参考单元").select_option(str(sent[0]["topic_index"]))
            page.get_by_label("单元补充练习目标").select_option(sent[0]["target"])
            # The reviewed packet is deliberately not persisted. After reload
            # a new explicit review of this original ID is required.
            page.evaluate("window.confirm=()=>false")
            submit()
            expect(checks).to_be_enabled()
            assert len(sent) == 1
            page.evaluate("window.confirm=()=>true")
        submit()
        expect(pending).to_contain_text("暂时无法查询")
        expect(checks).to_be_enabled()
        assert len(sent) == 2 and sent[0] == sent[1]
        assert page.context.request.get(root + "/" + job_id).ok
        assert locator() == saved
        # A lost status cannot create a replacement job, including a retry
        # initiated through the regular generation button.
        fault["post"] = "forbidden"
        submit()
        expect(pending).to_contain_text("暂时无法查询")
        expect(checks).to_be_enabled()
        assert len(sent) == 2
        # Explicit status query can confirm the original even when the list
        # refresh fails. Switch the source scope before returning to it.
        page.get_by_label("课程来源").select_option("reader")
        expect(checks).to_have_count(0)
        pending_source=page.get_by_role("complementary",name="其他待核对备课来源")
        pending_source.get_by_role("button",name="查看待核对备课：",exact=False).click()
        expect(pending).to_contain_text("暂时无法查询")
        assert locator() == saved
        fault["status"] = False
        checks.click()
        expect(confirmed).to_be_visible()
        expect(checks).to_be_enabled()
        assert locator() == saved
        # A fresh mount may read the exact ID without reconstructing any
        # source questions, receipt or approval.
        # Keep list failure active through reload. Source discovery is
        # independent of the jobs list and must still find the pending locator.
        page.reload()
        page.get_by_role("button",name="我的教材",exact=True).click()
        if source=="media":
            pending_source.get_by_role("button",name="查看待核对备课：",exact=False).click()
        expect(confirmed).to_be_visible()
        assert locator()==saved
        fault["list"] = False
        checks.click()
        expect(scope.get_by_text("已确认备课任务，确认课程后才可上课。", exact=True)).to_be_visible()
        expect(checks).to_have_count(0)
        assert locator() == []
        assert root+"?focus="+job_id in focused_lists
        result = page.context.request.get(root).json()
        assert len(result["jobs"]) == 1 and result["jobs"][0]["id"] == job_id
        assert len(sent) == 2
        print("PASS weak network: lost request, lost committed receipt, unavailable status/list, source switch and reload, one exact task", flush=True)
    finally:
        page.unroute(post_pattern, break_post)
        page.unroute(status_pattern, break_status)
        page.unroute(list_pattern, break_list)

"""Browser acceptance on a disposable HTTPS pilot; creates synthetic records.

Run with Playwright installed, SFB_PILOT_ORIGIN and STUDY_EDITOR_KEY set.
Optional SFB_CHROMIUM points to an installed Chromium binary.
Optional SFB_RESTART invokes a local test-only API/PostgreSQL restart executable.
"""
import os
import re
import ssl
import subprocess
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

origin = os.environ["SFB_PILOT_ORIGIN"].rstrip("/")
if not origin.startswith("https://") or os.getenv("SFB_DISPOSABLE_PILOT") != "1":
    raise SystemExit("Set SFB_DISPOSABLE_PILOT=1 only for an isolated HTTPS test environment.")
key = os.environ["STUDY_EDITOR_KEY"]
ignore_certificate = os.getenv("SFB_TEST_CERTIFICATE") == "1"
slug = "qa-mobile-colors"
title = "QA Mobile Colors"


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def received(page, ending, action, method="POST"):
    with page.expect_response(lambda r: r.url.endswith(ending) and r.request.method == method) as call:
        action()
    assert call.value.ok, (ending, call.value.status)
    return call.value.json()


def login(teacher):
    teacher.goto(origin + "/?mode=studio")
    teacher.get_by_label("教研密钥").fill(key)
    received(teacher, "/api/studio/login", lambda: click(teacher, "登录教研工作台"))


def invite(teacher):
    received(teacher, "/api/studio/invitations", lambda: click(teacher, "生成手机课堂邀请"))
    return teacher.get_by_label("手机课堂链接").input_value()


def learner_context(browser):
    return browser.new_context(
        viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
        ignore_https_errors=ignore_certificate,
    )


def state(context, sid):
    response = context.request.get(origin + "/api/classrooms/" + sid)
    assert response.ok, response.status
    return response.json()


with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.getenv("SFB_CHROMIUM"),
        args=["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"])
    desktop = browser.new_context(ignore_https_errors=ignore_certificate)
    teacher = desktop.new_page()
    teacher.on("dialog", lambda dialog: dialog.accept())
    login(teacher)
    teacher.get_by_label("课程模板").select_option("my-colors")
    click(teacher, "复制为新课程")
    teacher.get_by_label("新课程标识").fill(slug)
    teacher.get_by_label("课程标题").fill(title)
    teacher.get_by_label("启用听音选图").check()
    received(teacher, "/api/studio/drafts/" + slug, lambda: click(teacher, "保存云端草稿"), "PUT")
    teacher.reload()
    teacher.get_by_label("课程模板").select_option("my-colors")
    click(teacher, "复制为新课程")
    teacher.get_by_label("新课程标识").fill(slug)
    received(teacher, "/api/studio/drafts/" + slug, lambda: click(teacher, "读取云端草稿"), "GET")
    expect(teacher.get_by_label("课程标题")).to_have_value(title)
    preview = received(teacher, "/api/studio/preview", lambda: click(teacher, "生成预览"))
    assert preview["room"]["phase"] == "listening"
    first = received(teacher, "/api/studio/publish", lambda: click(teacher, "确认发布"))
    assert first["version"] == 1
    link = invite(teacher)
    mobile = learner_context(browser)
    student = mobile.new_page()
    student.goto(link)
    room = received(student, "/api/classrooms", lambda: click(student, "进入受邀课堂"))
    sid = room["session_id"]
    assert room["course"]["version"] == 1 and "correct_option_id" not in str(room)
    assert not student.evaluate("location.hash")
    assert not student.evaluate("sessionStorage.getItem('study-for-baby-pending-invitation')")

    stranger = learner_context(browser)
    outsider = stranger.new_page()
    outsider.goto(link)
    with outsider.expect_response(lambda r: r.url.endswith("/api/classrooms") and r.request.method == "POST") as rejected:
        click(outsider, "进入受邀课堂")
    assert rejected.value.status == 403
    assert stranger.request.get(origin + "/api/classrooms/" + sid).status == 404
    assert stranger.request.get(origin + "/api/studio/reports").status == 401

    # Browser waits for the actual pinned MP3's ended event, not a simulated POST.
    expect(student.get_by_role("button", name="选择第 1 张图", exact=True)).to_have_count(0)
    audio = received(student, "/events", lambda: click(student, "播放题目"))
    assert audio["phase"] == "listening_choice" and len(audio["evidence"]) == 1
    student.reload()
    expect(student.get_by_role("button", name=re.compile("选择第.*张图")).first).to_be_visible()

    event_route = "**/api/classrooms/*/events"
    student.route(event_route, lambda route: route.abort())
    with student.expect_event("requestfailed", lambda r: r.url.endswith("/events")):
        student.get_by_role("button", name=re.compile("选择第.*张图")).first.click()
    expect(student.get_by_role("button", name="重试发送结果")).to_be_visible()
    assert len(state(mobile, sid)["evidence"]) == 1  # Not delivered, not saved.
    student.unroute(event_route)
    delivered = []
    def hide_ack(route):
        response = route.fetch()
        delivered.append((route.request.post_data_json, response.status))
        route.abort()
    student.route(event_route, hide_ack)
    with student.expect_event("requestfailed", lambda r: r.url.endswith("/events")):
        click(student, "重试发送结果")
    expect(student.get_by_role("button", name="重试发送结果")).to_be_visible()
    # If the request was committed but its response is lost, retry uses the same event ID.
    assert delivered[0][1] == 200 and len(state(mobile, sid)["evidence"]) == 2
    student.unroute(event_route)
    with student.expect_request(lambda r: r.url.endswith("/events")) as retried:
        answered = received(student, "/events", lambda: click(student, "重试发送结果"))
    assert answered["phase"] == "demo" and len(answered["evidence"]) == 2
    assert delivered[0][0] == retried.value.post_data_json

    teacher.get_by_label("课程标题").fill(title + " V2")
    received(teacher, "/api/studio/preview", lambda: click(teacher, "生成预览"))
    assert received(teacher, "/api/studio/publish", lambda: click(teacher, "确认发布"))["version"] == 2
    next_student = learner_context(browser).new_page()
    next_student.goto(invite(teacher))
    next_room = received(next_student, "/api/classrooms", lambda: click(next_student, "进入受邀课堂"))
    assert next_room["course"]["version"] == 2

    if os.getenv("SFB_RESTART"):
        subprocess.run([os.environ["SFB_RESTART"]], check=True)
        context = ssl._create_unverified_context() if ignore_certificate else None
        for _ in range(100):
            try:
                if urlopen(origin + "/api/health", context=context, timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(0.1)
        else:
            raise AssertionError("Pilot API did not recover from restart")

    student.reload()
    expect(student.get_by_role("button", name="继续", exact=True)).to_be_visible()
    assert state(mobile, sid)["course"]["version"] == 1
    current = received(student, "/events", lambda: click(student, "继续"))
    assert current["phase"] == "picture"
    for expected in ("transfer", "done"):
        option = student.get_by_role("button", name=re.compile("选择.*红色")).first
        current = received(student, "/events", option.click)
        assert current["phase"] == expected
    teacher.reload()
    reports = received(teacher, "/api/studio/reports", lambda: click(teacher, "刷新课堂记录"), "GET")
    report = next(x for x in reports["sessions"] if x["id"] == sid)
    assert report["stage"] == "done" and report["course_version"] == 1 and len(report["evidence"]) == 5
    expect(teacher.get_by_text("听音选图答对", exact=True)).to_be_visible()
    teacher.get_by_label("课程模板").select_option(slug)
    unused_link = invite(teacher)
    paused = received(teacher, "/pause", lambda: click(teacher, "暂停开课"))
    assert paused["paused"] and state(mobile, sid)["phase"] == "done"
    outsider.goto(unused_link)
    with outsider.expect_response(lambda r: r.url.endswith("/api/classrooms") and r.request.method == "POST") as rejected:
        click(outsider, "进入受邀课堂")
    assert rejected.value.status == 403
    received(teacher, "/api/studio/releases/" + slug, lambda: click(teacher, "读取发布历史"), "GET")
    teacher.get_by_label("历史版本").select_option("1")
    v3 = received(teacher, "/republish", lambda: click(teacher, "将历史版发布为新版本"))
    assert v3["version"] == 3 and v3["title"] == title and state(mobile, sid)["course"]["version"] == 1
    print("PASS: real HTTPS browser; Studio draft recovery/publish; one-time invitation; mobile audio;"
          " request lost and response lost; version pin; report; restart=" + str(bool(os.getenv("SFB_RESTART"))))

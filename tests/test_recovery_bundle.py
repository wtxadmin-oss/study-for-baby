"""Recovery contract tests. Optional real-PostgreSQL acceptance uses disposable DBs only."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sys
import wave
from uuid import uuid4

import pytest

repo = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(repo / "scripts"))
from recovery_bundle import (DUMP, MANIFEST, ROOTS, Postgres, RecoveryError,
                             copy_inventory, fingerprint, inventory, restore,
                             safe_relative, snapshot, verify)

REVISION = "3a1d46d982a095be4a8dbfcffe96111af6be7010"


def assets_at(path):
    path.mkdir()
    for folder in ROOTS:
        (path / folder).mkdir()
    return path


@pytest.mark.parametrize("name", ["../objects/file", "objects/../file", "objects/x/../../file", "objects//x", "objects\\x", "/objects/x", "objects/C:/file", "other/x", "objects"])
def test_untrusted_paths_rejected(name):
    with pytest.raises(RecoveryError):
        safe_relative(name)


def make_bundle(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    assets = assets_at(bundle / "assets")
    (assets / "objects" / "sample").write_bytes(b"content")
    (bundle / DUMP).write_bytes(b"synthetic test of manifest only")
    doc = {"schema": 1, "created_at": "2026-12-28T07:00:00+00:00", "revision": REVISION,
           "roots": list(ROOTS), "dump": fingerprint(bundle / DUMP), "files": inventory(assets)}
    (bundle / MANIFEST).write_text(json.dumps(doc), encoding="utf-8")
    return bundle, assets, doc


def test_complete_inventory_and_tamper(tmp_path):
    bundle, assets, doc = make_bundle(tmp_path)
    assert verify(bundle) == doc
    item = assets / "objects" / "sample"
    item.write_bytes(b"changed")  # same length as the original; hash must fail.
    with pytest.raises(RecoveryError, match="hash mismatch"):
        verify(bundle)
    item.write_bytes(b"content")
    (assets / "family-media" / "extra").write_bytes(b"unexpected")
    with pytest.raises(RecoveryError, match="hash mismatch"):
        verify(bundle)
    (assets / "family-media" / "extra").unlink()
    (bundle / DUMP).write_bytes(b"tampered")
    with pytest.raises(RecoveryError, match="dump hash"):
        verify(bundle)


def test_manifest_traversal_and_incomplete(tmp_path):
    bundle, _, doc = make_bundle(tmp_path)
    doc["files"]["objects/../outside"] = {"sha256": "a" * 64, "size": 0}
    (bundle / MANIFEST).write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(RecoveryError, match="Invalid relative asset path"):
        verify(bundle)
    (bundle / MANIFEST).unlink()
    with pytest.raises(RecoveryError, match="Incomplete"):
        verify(bundle)


def test_linked_assets_and_collision_refused(tmp_path):
    assets = assets_at(tmp_path / "assets")
    target = tmp_path / "private"
    target.write_bytes(b"never include this")
    link = assets / "objects" / "link"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    with pytest.raises(RecoveryError, match="regular files"):
        inventory(assets)
    link.unlink()
    (assets / "objects" / "A").write_bytes(b"A")
    (assets / "objects" / "a").write_bytes(b"a")
    if len(list((assets / "objects").iterdir())) == 2:
        with pytest.raises(RecoveryError, match="Case-conflicting"):
            inventory(assets)


def test_exclusive_asset_copy(tmp_path):
    source = assets_at(tmp_path / "assets")
    (source / "narration" / "clip").write_bytes(b"fixture")
    target = tmp_path / "target"
    target.mkdir()
    expected = inventory(source)
    copy_inventory(source, target, expected)
    assert inventory(target) == expected
    with pytest.raises(FileExistsError):
        copy_inventory(source, target, expected)
    assert inventory(target) == expected


def test_local_database_name_and_restore_guards(tmp_path):
    with pytest.raises(RecoveryError):
        Postgres(tmp_path, 15432, "company", "user")
    with pytest.raises(RecoveryError):
        Postgres(tmp_path, 15432, "study_for_baby", "user", restore=True)
    with pytest.raises(RecoveryError):
        Postgres(tmp_path, 15432, "sfb_restore_", "user", restore=True)
    pg = Postgres(tmp_path, 15432, "sfb_fixture", "test")
    assert pg.connection[:2] == ["-h", "127.0.0.1"]
    assets = assets_at(tmp_path / "assets")
    with pytest.raises(RecoveryError, match="Confirm application writes stopped"):
        snapshot(assets, tmp_path / "bundle", pg, REVISION, quiesced=False)
    with pytest.raises(RecoveryError, match="overlap"):
        snapshot(assets, assets / "bundle", pg, REVISION, quiesced=True)


def test_real_full_lesson_recovery(tmp_path, monkeypatch):
    """Explicit synthetic PG source + pristine restore target; no network providers."""
    if os.getenv("SFB_DISPOSABLE_RECOVERY") != "1":
        pytest.skip("Explicit disposable recovery environment required")
    sys.path.insert(0, str(repo / "backend"))
    import psycopg
    from fastapi.testclient import TestClient
    from pypdf import PdfWriter
    import ai_draft
    import open_reading
    from authoring_queue import AuthoringQueue
    from family_authoring import prepare_family
    from family_narration import _path
    from main import create_app
    from store import PostgreSQL

    port = int(os.environ["SFB_RECOVERY_TEST_PORT"])
    pg_bin = Path(os.environ["SFB_RECOVERY_TEST_PG_BIN"])
    user = os.environ["SFB_RECOVERY_TEST_USER"]
    suffix = uuid4().hex[:10]
    source_db, target_db = f"sfb_source_{suffix}", f"sfb_restore_{suffix}"
    admin = f"host=127.0.0.1 port={port} user={user} dbname=postgres"
    from psycopg import sql
    with psycopg.connect(admin, autocommit=True) as con:
        for name in (source_db, target_db):
            con.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    source_dsn = f"host=127.0.0.1 port={port} user={user} dbname={source_db}"
    target_dsn = f"host=127.0.0.1 port={port} user={user} dbname={target_db}"
    source_pg = Postgres(pg_bin, port, source_db, user)
    target_pg = Postgres(pg_bin, port, target_db, user, restore=True)
    source = assets_at(tmp_path / "original")
    dest = tmp_path / "restored"
    bundle = tmp_path / "bundle"

    def configure_storage(root):
        for env, folder in {"STUDY_KNOWLEDGE_STORAGE": "objects", "STUDY_FAMILY_MEDIA_STORAGE": "family-media",
                            "STUDY_READING_STORAGE": "open-readers", "STUDY_TTS_STORAGE": "narration",
                            "STUDY_MATERIAL_STORAGE": "materials"}.items():
            monkeypatch.setenv(env, str(root / folder))

    configure_storage(source)
    monkeypatch.setenv("STUDY_EDITOR_KEY", "synthetic-recovery-test-key-not-a-secret")
    monkeypatch.delenv("STUDY_VOLCENGINE_SPEECH_API_KEY", raising=False)
    monkeypatch.setattr(ai_draft, "_configuration", lambda: None)
    # Fixture pages are synthetic blank PDFs; content extraction is deliberately
    # stubbed for curriculum generation only. Actual PDFium rendering and file
    # lookup are exercised both before and after restoring, with distinct bytes.
    pdf = PdfWriter()
    for n in range(10):
        pdf.add_blank_page(width=130 + n, height=200 + n)
    book_path = source / "open-readers" / "i-like-to-read.pdf"
    pdf.write(book_path)
    fixture = {n: "Read together." for n in open_reading.PAGES}
    fixture.update({4: "My sister is asleep.", 6: "My mother and grandmother are busy.", 9: "I can read to myself!"})
    monkeypatch.setattr(open_reading, "read_pages", lambda _: fixture)
    def offline(*args, **kwargs):
        raise AssertionError("Network not allowed in restore acceptance")
    monkeypatch.setattr(open_reading, "build_opener", offline)
    raw = io.BytesIO()
    with wave.open(raw, "wb") as output:
        output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        output.writeframes(b"\x00" * 160)
    upload_bytes = raw.getvalue()

    db = PostgreSQL(source_dsn)
    db.migrate()
    # Named staff provenance is real review history, not an asset manifest
    # hint or a field that may be silently replaced during restore.
    import staff_identity as staff
    from curriculum import colors_draft
    named_editor=staff.issue(db,"editor","Synthetic recovery author")
    named_reviewer=staff.issue(db,"reviewer","Synthetic recovery reviewer")
    with monkeypatch.context() as named:
        for key,value in {"STUDY_PILOT_MODE":"1","STUDY_PUBLIC_ORIGIN":"https://recovery-staff.test",
            "STUDY_REQUIRE_REVIEW":"1","STUDY_PILOT_NAMED_STAFF":"1"}.items():
            named.setenv(key,value)
        origin="https://recovery-staff.test"
        with TestClient(create_app(db),base_url=origin,headers={"Origin":origin}) as t, TestClient(create_app(db),base_url=origin,headers={"Origin":origin}) as r:
            assert t.post("/api/studio/login",json={"key":named_editor["credential"]}).is_success
            assert r.post("/api/reviewer/login",json={"key":named_reviewer["credential"]}).is_success
            preview=t.post("/api/studio/preview",json={"course_id":"qa-recovery-staff","expected_version":0,
                "draft":colors_draft().model_dump(mode="json")})
            assert preview.is_success
            history=[{"event_id":str(uuid4()),"activity_id":a,"kind":k,**choice}
                for a,k,choice in [("demo","continue",{}),("picture","picture",{"choice":"red"}),("transfer","transfer",{"choice":"red"})]]
            review=t.post("/api/studio/reviews",json={"preview_token":preview.json()["preview_token"],"history":history})
            assert review.is_success
            staff_review=review.json()["id"]
            path="/api/reviewer/reviews/"+staff_review
            assert r.post(path+"/decision",json={"status":"approved","note":"Synthetic recovery decision"}).is_success
            assert r.post(path+"/release",json={"channel":"test"}).is_success
            revoked_token=r.cookies.get(staff.REVIEWER_COOKIE)
            assert staff.revoke(db,named_reviewer["id"])
            assert r.get("/api/reviewer/reviews").status_code==401
            assert t.delete("/api/studio/login").is_success
    def guardian(database):
        c = TestClient(create_app(database))
        request = c.post("/api/studio/families", headers={"X-Editor-Key": os.environ["STUDY_EDITOR_KEY"]})
        assert request.status_code == 200, request.text
        assert c.post("/api/family/login", json={"key": request.json()["key"]}).status_code == 200
        return c
    owner, other = guardian(db), guardian(db)
    teacher_headers = {"X-Editor-Key": os.environ["STUDY_EDITOR_KEY"]}
    object_bytes = b"Synthetic teacher knowledge fixture."
    knowledge = owner.post("/api/studio/knowledge/documents", headers=teacher_headers,
                           files={"file": ("fixture.txt", object_bytes, "text/plain")})
    assert knowledge.status_code == 202, knowledge.text
    object_digest = hashlib.sha256(object_bytes).hexdigest()
    object_path = source / "objects" / object_digest[:2] / object_digest
    from PIL import Image
    picture = io.BytesIO()
    Image.new("RGB", (8, 8), "blue").save(picture, format="PNG")
    image_bytes = picture.getvalue()
    material = owner.post("/api/studio/materials", headers=teacher_headers,
                          files={"file": ("fixture.png", image_bytes, "image/png")})
    assert material.status_code == 201, material.text
    material_id = material.json()["id"]
    assert owner.post(f"/api/studio/materials/{material_id}/review", headers=teacher_headers,
                      json={"status": "approved"}).status_code == 200
    family = "/api/family"
    upload = owner.post(family + "/library/media", files={"file": ("fixture.wav", upload_bytes, "audio/wav")})
    assert upload.status_code == 201, upload.text
    media = family + "/library/media/" + upload.json()["id"] + "/content"
    from test_private_reading import pdf_bytes
    private_pdf = pdf_bytes(["Private synthetic first page.", "The book is on the table."])
    def private_upload(client):
        res = client.post(family + "/library/readers", data={"title": "Private fixture", "rights": "true"},
                          files={"file": ("private.pdf", private_pdf, "application/pdf")})
        assert res.status_code == 201, res.text
        return res.json()
    private = private_upload(owner)
    private_copy = private_upload(other)
    assert private_copy["sha256"] == private["sha256"] and private_copy["id"] != private["id"]
    private_page_url = family + "/library/readers/" + private["id"] + "/page/1"
    private_page_bytes = owner.get(private_page_url).content
    assert private_page_bytes.startswith(b"\x89PNG") and other.get(private_page_url).status_code == 404
    with db.transaction() as connection:
        owner_id = connection.execute("SELECT family_id FROM family_readers WHERE id=%s", (private["id"],)).fetchone()["family_id"]
        other_id = connection.execute("SELECT family_id FROM family_readers WHERE id=%s", (private_copy["id"],)).fetchone()["family_id"]
    # Restoring a pilot must not reset private OCR's rolling attempt budget.
    from reader_ocr import reserve_private_attempt
    reserve_private_attempt(db,owner_id)
    from private_source_asr import reserve
    reserve(db,owner_id,5000)
    with db.transaction() as connection:
        ocr_attempt=connection.execute("SELECT family_id,attempted_at FROM family_reader_ocr_attempts").fetchone()
        assert ocr_attempt["family_id"]==owner_id
        source_asr_attempt=connection.execute("SELECT family_id,duration_ms,attempted_at FROM family_source_asr_attempts").fetchone()
        assert source_asr_attempt["family_id"]==owner_id and source_asr_attempt["duration_ms"]==5000
    private_path = source / "open-readers" / "private" / owner_id.hex / (private["sha256"] + ".pdf")
    other_private_path = source / "open-readers" / "private" / other_id.hex / (private["sha256"] + ".pdf")
    # A reviewed raster page is private persistent metadata and original bytes.
    from test_reader_ocr import scan_pdf_bytes
    scan_pdf=scan_pdf_bytes(["Synthetic scan has a blue chair."])
    scan=owner.post(family+"/library/readers",data={"title":"Scan recovery fixture","rights":"true"},
                    files={"file":("scan.pdf",scan_pdf,"application/pdf")}).json()
    scan_text_url=family+"/library/readers/"+scan["id"]+"/text/1"
    checked=owner.put(family+"/library/readers/"+scan["id"]+"/scan-text/1",
                     json={"text":"Synthetic scan has a blue chair.","confirm":True})
    assert checked.status_code==200,checked.text
    scan_text=owner.get(scan_text_url).json()
    assert scan_text["origin"]=="guardian_reviewed_scan" and other.get(scan_text_url).status_code==404
    scan_page_url=family+"/library/readers/"+scan["id"]+"/page/1"
    scan_png=owner.get(scan_page_url).content
    assert scan_png.startswith(b"\x89PNG")
    reader_draft_url=family+"/library/readers/"+scan["id"]+"/drafts/1/1"
    blank={"page":1,"question":"Unfinished scan question","correct":"","alternate":"","evidence":""}
    reader_draft=owner.put(reader_draft_url,json={"source_sha256":scan["sha256"],"expected_revision":0,
        "draft":{"title":"Incomplete scan draft","objective":"","checks":[blank],"homework":blank}})
    assert reader_draft.status_code==200,reader_draft.text
    saved_reader_draft=reader_draft.json()
    assert saved_reader_draft["revision"]==1
    private_job_id = str(uuid4())
    brief = {"request_id": private_job_id, "reader_id": private["id"], "title": "Private full unit", "objective": "Location words",
             "first_page": 1, "last_page": 2, "confirm_reviewed": True,
             "understanding": {"page": 1, "question": "Which page?", "correct": "First", "alternate": "Last", "evidence": "Private synthetic first page"},
             "homework": {"page": 2, "question": "Where is the book?", "correct": "On the table", "alternate": "On the chair", "evidence": "book is on the table"}}
    assert owner.post(family + "/reader-authoring-jobs", json=brief).status_code == 202
    queue = AuthoringQueue(db)
    private_job = queue.claim(allow_model=False)
    queue.succeed(private_job, prepare_family(private_job["request"]), [])
    private_course = owner.post(family + "/authoring-jobs/" + private_job_id + "/approve")
    assert private_course.status_code == 200, private_course.text
    search = owner.post(family + "/library/discover", json={"query": "I like to read!"}).json()
    book = owner.post(family + "/library/textbooks", json={"receipt": search["candidates"][0]["receipt"]}).json()
    job_id = str(uuid4())
    job_path = family + "/authoring-jobs"
    assert owner.post(job_path, json={"request_id": job_id, "book_id": book["id"], "topic_index": 0,
                                    "target": "full-reading", "mode": "template"}).status_code == 202
    queue = AuthoringQueue(db)
    job = queue.claim(allow_model=False)
    result = prepare_family(job["request"])
    result["draft"]["workflow"][1]["asset_id"] = material_id
    queue.succeed(job, result, [])
    approved = owner.post(job_path + "/" + job_id + "/approve")
    assert approved.status_code == 200, approved.text
    child = owner.post(family + "/learners", json={"label": "Synthetic recovery", "consent": True}).json()
    granted=owner.put(family+"/learners/"+child["id"]+"/local-speech-consent",json={"consent":True}).json()
    assert granted["local_speech_consent"] and not granted["media_consent"] and not granted["private_speech_consent"]
    # Synthetic persisted consent from a separate private pilot; the restore
    # itself must not enable ASR or create a per-use ticket.
    with db.transaction() as connection:
        connection.execute("UPDATE learners SET private_speech_consent=true WHERE id=%s",(child["id"],))
    private_room = owner.post(family + "/learners/" + child["id"] + "/classrooms", json={"course_id": private_course.json()["course_id"]}).json()
    private_room_page = "/api/classrooms/" + private_room["session_id"] + "/reader-page/1"
    assert owner.get(private_room_page).content == private_page_bytes
    assert other.get(private_room_page).status_code == 404
    from test_workbook_companion import fixture as paired_fixture
    pair,paired_brief,paired_pupil,workbook,workbook_pdf,pair_body = paired_fixture(owner)
    # Preserve the old book-only draft path and exercise the expanded
    # original-unit target in a published/restored immutable source.
    apple_pupil_pdf=pdf_bytes(["Unit 1 Our new school","The book is on the table. An apple."])
    apple_pupil=owner.post(family+"/library/readers",data={"title":"Synthetic recovery apple pupil","rights":"true"},
                          files={"file":("apple-pupil.pdf",apple_pupil_pdf,"application/pdf")})
    assert apple_pupil.status_code==201,apple_pupil.text
    pair_body["pupil_book"]={**pair_body["pupil_book"],"reader_id":apple_pupil.json()["id"]}
    workbook_pdf=pdf_bytes(["Unit 1 Our new school","2 Draw a chair. 3 Count the pencils."])
    workbook=owner.post(family+"/library/readers",data={"title":"Synthetic multi workbook","rights":"true"},
                        files={"file":("multi.pdf",workbook_pdf,"application/pdf")}).json()
    pair_body["activity_book"]={**pair_body["activity_book"],"reader_id":workbook["id"]}
    pair=owner.post(family+"/library/unit-sources",json=pair_body).json()
    first=paired_brief.pop("workbook")
    paired_brief.update(manifest_id=pair["id"],workbook_exercises=[
        first,{**first,"label":"3 Count the pencils.","hint":"Point to each pencil."}])
    # Two separate source pins: one published, one only in an unfinished draft.
    import shutil
    companion_bytes,companion_mime,companion_name=image_bytes,"image/png","unit-companion.png"
    companion_scenes=[]
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        from test_family_scenes import scene_fixture
        companion_file=scene_fixture(tmp_path)
        companion_bytes,companion_mime,companion_name=companion_file.read_bytes(),"video/webm",companion_file.name
    companion=owner.post(family+"/library/media",files={"file":(companion_name,companion_bytes,companion_mime)})
    if companion_mime=="video/webm":
        for at,color in [(200,"red"),(2200,"blue")]:
            preview=owner.post(family+"/library/media/"+companion.json()["id"]+"/scene-preview",json={"confirm":True,"at_ms":at})
            assert preview.status_code==200,preview.text
            companion_scenes.append({"at_ms":at,"frame_sha":preview.json()["frame_sha"],"description":"Look at the "+color+" screen."})
    draft_only=owner.post(family+"/library/media",files={"file":("unit-draft.png",image_bytes,"image/png")})
    assert companion.status_code==draft_only.status_code==201
    def unit_pin(media,page):
        return {"page":page,"media_id":media.json()["id"],"sha256":hashlib.sha256(image_bytes).hexdigest(),"label":"Look at the blue card."}
    companion_pin={**unit_pin(companion,1),"sha256":hashlib.sha256(companion_bytes).hexdigest()}
    if companion_scenes:
        companion_pin["scenes"]=companion_scenes
    paired_brief["unit_media"]=[companion_pin]
    unit_caption_pin=None
    if companion_scenes:
        from test_family_caption import caption_fixture
        caption_dir=tmp_path/"unit-caption-recovery";caption_dir.mkdir()
        caption_file=caption_fixture(caption_dir)
        unit_caption_bytes=caption_file.read_bytes()
        caption_upload=owner.post(family+"/library/media",files={"file":(caption_file.name,unit_caption_bytes,"video/webm")})
        assert caption_upload.status_code==201,caption_upload.text
        cid=caption_upload.json()["id"]
        extracted=owner.post(family+"/library/media/"+cid+"/captions",json={"confirm":True,"track":1}).json()
        unit_caption_pin={"page":2,"media_id":cid,"sha256":extracted["media_sha"],"label":"Watch the original video.",
                          "captions":{"track":1,"track_sha":extracted["track_sha"],"cues":extracted["cues"]}}
        paired_brief["unit_media"].append(unit_caption_pin)
    vocab=[{"page":1,"phrase":"school","explanation":"A place to learn."},{"page":2,"phrase":"table","explanation":"A piece of furniture."}]
    paired_brief["reader_vocabulary"]=vocab
    companion_path=source/"family-media"/owner_id.hex/companion.json()["id"].replace("-","")
    draft_companion_path=source/"family-media"/owner_id.hex/draft_only.json()["id"].replace("-","")
    draft_url=family+"/library/unit-sources/"+pair["id"]+"/draft"
    draft_payload={"objective":"Incomplete synthetic recovery draft",
                   "checks":[{**paired_brief["understanding"],"alternate":""}],
                   "exercises":[{k:v for k,v in e.items() if k!="confirm_reviewed"} for e in paired_brief["workbook_exercises"]],
                   "pupil_audio":[], "unit_media":[unit_pin(draft_only,2)], "reader_vocabulary":vocab,
                   "unit_objects":[{"page":2,"target":"book"}]}
    draft_response=owner.put(draft_url,json={"manifest_digest":pair["digest"],"expected_revision":0,"draft":draft_payload})
    assert draft_response.status_code==200,draft_response.text
    saved_draft=draft_response.json()
    assert saved_draft["revision"]==1 and saved_draft["draft"]["checks"][0]["alternate"]==""
    assert owner.post(family+"/paired-reader-authoring-jobs",json=paired_brief).status_code==202
    paired_job=queue.claim(allow_model=False)
    queue.succeed(paired_job,prepare_family(paired_job["request"]),[])
    paired_course=owner.post(job_path+"/"+paired_brief["request_id"]+"/approve")
    assert paired_course.status_code==200,paired_course.text
    paired_room=owner.post(family+"/learners/"+child["id"]+"/classrooms",
                           json={"course_id":paired_course.json()["course_id"]}).json()
    paired_url="/api/classrooms/"+paired_room["session_id"]
    for kind,choice in (("continue",None),("continue",None),("continue",None),("picture","choice-a")):
        payload={"event_id":str(uuid4()),"activity_id":paired_room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        response=owner.post(paired_url+"/events",json=payload)
        assert response.status_code==200,response.text
        paired_room=response.json()
    unit_caption_room=None
    if unit_caption_pin:
        assert paired_room["phase"]=="w-unit-media-2"
        caption_url=paired_url+"/source-unit-captions/w-unit-media-2"
        assert owner.get(caption_url).json()=={"cues":unit_caption_pin["captions"]["cues"]}
        unit_caption_child=owner.post(family+"/learners",json={"label":"Synthetic caption recovery","consent":True}).json()["id"]
        unit_caption_room=owner.post(family+"/learners/"+unit_caption_child+"/classrooms",json={"course_id":paired_course.json()["course_id"]}).json()
        unit_caption_base="/api/classrooms/"+unit_caption_room["session_id"]
        for kind,choice in (("continue",None),("continue",None),("continue",None),("picture","choice-a")):
            payload={"event_id":str(uuid4()),"activity_id":unit_caption_room["phase"],"kind":kind}
            if choice:payload["choice"]=choice
            unit_caption_room=owner.post(unit_caption_base+"/events",json=payload).json()
        unit_caption_url=unit_caption_base+"/source-unit-captions/w-unit-media-2"
        assert owner.get(unit_caption_url).json()=={"cues":unit_caption_pin["captions"]["cues"]}
        assert other.get(unit_caption_url).status_code==404
        paired_room=owner.post(paired_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-unit-media-2","kind":"continue"}).json()
    first_attempt={"event_id":str(uuid4()),"activity_id":paired_room["phase"],"kind":"workbook_attempt"}
    paired_room=owner.post(paired_url+"/events",json=first_attempt).json()
    assert paired_room["phase"]=="w-workbook-2" and paired_room["workbook_progress"]["attempted"]==1
    workbook_url=paired_url+"/workbook-page/2"
    workbook_png=owner.get(workbook_url).content
    assert workbook_png.startswith(b"\x89PNG") and other.get(workbook_url).status_code==404
    pair_url=family+"/library/unit-sources/"+pair["id"]
    assert owner.get(pair_url).json()==pair
    workbook_path=source/"open-readers"/"private"/owner_id.hex/(workbook["sha256"]+".pdf")
    companion_child=owner.post(family+"/learners",json={"label":"Synthetic companion recovery","consent":True}).json()["id"]
    companion_room=owner.post(family+"/learners/"+companion_child+"/classrooms",
        json={"course_id":paired_course.json()["course_id"]}).json()
    companion_url="/api/classrooms/"+companion_room["session_id"]
    companion_room=owner.post(companion_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-read-1","kind":"continue"}).json()
    companion_replay=companion_url+"/source-media?step_id=w-unit-media-1"
    assert companion_room["phase"]=="w-unit-media-1" and owner.get(companion_replay).content==companion_bytes
    assert other.get(companion_replay).status_code==404
    companion_frames=companion_url+"/source-unit-scene/w-unit-media-1/"
    for i,scene in enumerate(companion_scenes):
        assert hashlib.sha256(owner.get(companion_frames+str(i)).content).hexdigest()==scene["frame_sha"]
        assert other.get(companion_frames+str(i)).status_code==404
    # Restore the exact scanned workbook locator and reviewed transcript,
    # independently of the current editable scan review.
    from test_scan_workbook import mixed_pdf,REGION
    mixed=mixed_pdf(["Unit 1 Our new school"],["2 Draw a chair."])
    scanned_workbook=owner.post(family+"/library/readers",data={"title":"Scanned workbook recovery","rights":"true"},
        files={"file":("mixed.pdf",mixed,"application/pdf")}).json()
    scan_pair=owner.post(family+"/library/unit-sources",json={**pair_body,
        "activity_book":{**pair_body["activity_book"],"reader_id":scanned_workbook["id"]}}).json()
    scan_review=family+"/library/readers/"+scanned_workbook["id"]+"/scan-text/2"
    assert owner.put(scan_review,json={"text":"2 Draw a chair.","confirm":True}).status_code==200
    scan_brief={k:v for k,v in paired_brief.items() if k not in {"workbook_exercises","unit_media"}}
    scan_brief.update(request_id=str(uuid4()),manifest_id=scan_pair["id"],workbook={**first,"scan_region":REGION})
    assert owner.post(family+"/paired-reader-authoring-jobs",json=scan_brief).status_code==202
    scan_job=queue.claim(allow_model=False)
    queue.succeed(scan_job,prepare_family(scan_job["request"]),[])
    scan_course=owner.post(job_path+"/"+scan_brief["request_id"]+"/approve")
    assert scan_course.status_code==200,scan_course.text
    scan_room=owner.post(family+"/learners/"+child["id"]+"/classrooms",json={"course_id":scan_course.json()["course_id"]}).json()
    scan_room_url="/api/classrooms/"+scan_room["session_id"]
    for kind,choice in (("continue",None),("continue",None),("picture","choice-a")):
        payload={"event_id":str(uuid4()),"activity_id":scan_room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        scan_room=owner.post(scan_room_url+"/events",json=payload).json()
    assert scan_room["activity"]["workbook_region"]==REGION
    scan_workbook_url=scan_room_url+"/workbook-page/2"
    scan_workbook_png=owner.get(scan_workbook_url).content
    assert scan_workbook_png.startswith(b"\x89PNG")
    assert owner.put(scan_review,json={"text":"Later correction of editable transcription.","confirm":True}).status_code==200
    # A separate pupil activity resumes at its exact original page and audio,
    # with its own attempted/playback count independent from the final workbook.
    from test_pupil_activities import paired as pupil_activity_pair
    _,printed_brief,_,_,_=pupil_activity_pair(owner,listening=True)
    printed_brief["pupil_exercises"]=printed_brief["pupil_exercises"][:2]
    from test_workbook_audio import wav_bytes
    printed_audio_bytes=wav_bytes(875)
    printed_upload=owner.post(family+"/library/media",files={"file":("pupil-activity.wav",printed_audio_bytes,"audio/wav")})
    assert printed_upload.status_code==201,printed_upload.text
    printed_asset=printed_upload.json()["id"]
    printed_audio_path=source/"family-media"/owner_id.hex/printed_asset.replace("-","")
    printed_brief["pupil_exercises"][1]["audio"]["media_id"]=printed_asset
    assert owner.post(family+"/paired-reader-authoring-jobs",json=printed_brief).status_code==202
    printed_job=queue.claim(allow_model=False)
    queue.succeed(printed_job,prepare_family(printed_job["request"]),[])
    printed_course=owner.post(job_path+"/"+printed_brief["request_id"]+"/approve")
    assert printed_course.status_code==200,printed_course.text
    printed_room=owner.post(family+"/learners/"+child["id"]+"/classrooms",json={"course_id":printed_course.json()["course_id"]}).json()
    printed_url="/api/classrooms/"+printed_room["session_id"]
    for phase,kind in (("w-read-1","continue"),("w-read-2","continue"),("w-pupil-activity-1","pupil_activity_attempt")):
        resp=owner.post(printed_url+"/events",json={"event_id":str(uuid4()),"activity_id":phase,"kind":kind})
        assert resp.status_code==200,resp.text
        printed_room=resp.json()
    assert printed_room["phase"]=="w-pupil-activity-2"
    assert printed_room["pupil_activity_progress"]["attempted"]==1 and printed_room["workbook_progress"]["attempted"]==0
    printed_page=printed_url+"/pupil-activity-page/2"
    printed_png=owner.get(printed_page).content
    printed_audio_url=printed_url+"/pupil-activity-audio/w-pupil-activity-2"
    printed_audio=owner.get(printed_audio_url)
    assert printed_audio.status_code==200 and printed_audio.content==printed_audio_bytes,printed_audio.status_code
    assert other.get(printed_audio_url).status_code==404
    played=owner.post(printed_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-pupil-activity-2","kind":"pupil_activity_audio_played"})
    assert played.status_code==200,played.text
    printed_room=played.json()
    assert printed_room["pupil_activity_progress"]["audio_played"]==1
    assert printed_png.startswith(b"\x89PNG")
    assert other.get(printed_page).status_code==404
    # This fixture represents an older course, so the additional recovery
    # example must not consume today's six-job authoring budget. Do not
    # relax rate limits in production or alter its learning evidence.
    with db.transaction() as connection:
        connection.execute("UPDATE authoring_jobs SET created_at=now()-interval '25 hours' WHERE id=%s",(printed_brief["request_id"],))
    # Original audio is independently pinned, including playback observation.
    from test_workbook_audio import make_audio_pair
    voice_brief=make_audio_pair(owner)
    voice_brief["workbook_exercises"][0]["audio"]["media_id"]=upload.json()["id"]
    assert owner.post(family+"/paired-reader-authoring-jobs",json=voice_brief).status_code==202
    voice_job=queue.claim(allow_model=False)
    queue.succeed(voice_job,prepare_family(voice_job["request"]),[])
    voice_course=owner.post(job_path+"/"+voice_brief["request_id"]+"/approve").json()["course_id"]
    voice_room=owner.post(family+"/learners/"+child["id"]+"/classrooms",json={"course_id":voice_course}).json()
    voice_url="/api/classrooms/"+voice_room["session_id"]
    for kind,choice in (("continue",None),("continue",None),("picture","choice-a"),("workbook_audio_played",None)):
        payload={"event_id":str(uuid4()),"activity_id":voice_room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        r=owner.post(voice_url+"/events",json=payload)
        assert r.status_code==200,r.text
        voice_room=r.json()
    voice_audio_url=voice_url+"/workbook-audio/w-workbook-1"
    assert voice_room["activity"]["workbook_audio"]["played"] and owner.get(voice_audio_url).content==upload_bytes
    assert other.get(voice_audio_url).status_code==404
    voice_path=source/"family-media"/owner_id.hex/upload.json()["id"].replace("-","")
    # Pupil-book pins use their own namespace and original audio bytes.
    from test_pupil_audio import pupil_pair
    from test_workbook_audio import wav_bytes
    pupil_brief=pupil_pair(owner)
    pupil_bytes=wav_bytes(3210)
    pupil_file=owner.post(family+"/library/media",files={"file":("pupil.wav",pupil_bytes,"audio/wav")})
    assert pupil_file.status_code==201,pupil_file.text
    pupil_brief["pupil_audio"][0]["media_id"]=pupil_file.json()["id"]
    assert owner.post(family+"/paired-reader-authoring-jobs",json=pupil_brief).status_code==202
    pupil_job=queue.claim(allow_model=False);queue.succeed(pupil_job,prepare_family(pupil_job["request"]),[])
    pupil_course=owner.post(job_path+"/"+pupil_brief["request_id"]+"/approve").json()["course_id"]
    pupil_room=owner.post(family+"/learners/"+child["id"]+"/classrooms",json={"course_id":pupil_course}).json()
    pupil_url="/api/classrooms/"+pupil_room["session_id"]
    pupil_audio_url=pupil_url+"/pupil-audio/w-read-1"
    pupil_room=owner.post(pupil_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-read-1","kind":"pupil_audio_played"}).json()
    assert pupil_room["activity"]["pupil_audio"]["played"] and owner.get(pupil_audio_url).content==pupil_bytes
    pupil_path=source/"family-media"/owner_id.hex/pupil_file.json()["id"].replace("-","")
    # A new retake's adaptive focus is an immutable private checkpoint.
    child_path=family+"/learners/"+child["id"]
    scored=owner.post(child_path+"/classrooms",json={"course_id":"my-toys"}).json()
    scored_url="/api/classrooms/"+scored["session_id"]
    for kind,choice in (("camera_unavailable",None),("picture","other")):
        payload={"event_id":str(uuid4()),"step_id":"S04","kind":kind}
        if choice:payload["choice"]=choice
        response=owner.post(scored_url+"/events",json=payload)
        assert response.status_code==200,response.text
    review=owner.get(child_path+"/progress").json()["reviews"][0]
    with db.transaction() as connection:
        connection.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(review["id"],))
    retake=owner.post(child_path+"/reviews/"+review["id"]).json()
    retake_url="/api/classrooms/"+retake["session_id"]
    retake=owner.post(retake_url+"/events",json={"event_id":str(uuid4()),"step_id":"S04",
                       "kind":"camera_unavailable"}).json()
    assert retake["review_guidance"]["current_focus"] and retake["phase"]=="picture"
    room = owner.post(family + "/learners/" + child["id"] + "/classrooms", json={"course_id": approved.json()["course_id"]}).json()
    sid = room["session_id"]
    class_url = "/api/classrooms/" + sid
    event_id = str(uuid4())
    event = {"event_id": event_id, "step_id": "S04", "activity_id": room["phase"], "kind": "continue"}
    response = owner.post(class_url + "/events", json=event)
    assert response.status_code == 200, response.text
    next_room = response.json()
    page_url = class_url + "/reader-page/3"
    clip_url = class_url + "/narration/" + next_room["activity"]["id"]
    material_url = class_url + "/materials/" + material_id
    cached = _path(next_room["activity"]["prompt"])
    # A real bundled speech MP3, reused only as an offline recoverable fixture.
    clip_bytes = (repo / "frontend" / "public" / "audio" / "this-is-red-v1.mp3").read_bytes()
    cached.write_bytes(clip_bytes)
    page = owner.get(page_url)
    assert page.status_code == 200 and page.content.startswith(b"\x89PNG")
    assert owner.get(clip_url).content == clip_bytes
    assert owner.get(media).content == upload_bytes
    assert owner.get(material_url).content == image_bytes
    assert other.get(page_url).status_code == other.get(media).status_code == 404
    # Reviewed original video frames are regenerated from exact restored bytes;
    # no copied frame file is required for a complete recovery.
    import shutil
    scene_room=None
    caption_draft_url=None
    transcript_draft_url=None
    unit_voice_room=None
    from family_transcript import configuration
    if os.getenv("SFB_REAL_WINDOW_ASR")=="1" and configuration():
        from test_transcript_windows import original_windows
        transcript_file=original_windows(tmp_path)
        transcript_bytes=transcript_file.read_bytes()
        transcript_upload=owner.post(family+"/library/media",files={"file":(transcript_file.name,transcript_bytes,"audio/wav")})
        assert transcript_upload.status_code==201,transcript_upload.text
        transcript_id=transcript_upload.json()["id"]
        transcript_root=family+"/library/media/"+transcript_id
        transcript_request={"confirm":True,"track":0,"start_ms":0,"end_ms":5000}
        extracted=owner.post(transcript_root+"/transcriptions",json=transcript_request)
        assert extracted.status_code==200,extracted.text
        transcript=extracted.json();assert transcript["receipt"]
        transcript_draft_url=transcript_root+"/transcript-drafts/0/0-5000"
        empty_transcript={"cue_index":None,"question":"","correct":"","alternate":""}
        saved=owner.put(transcript_draft_url,json={"source_sha256":transcript["media_sha"],"track_sha":transcript["track_sha"],
            "proof":transcript["receipt"],"expected_revision":0,"draft":{"understanding":{**empty_transcript,"cue_index":0},
                "homework":empty_transcript,"additional_checks":[],"additional_teaching_cues":[],
                "corrections":[{"cue_index":0,"text":"Unfinished edit."}]}})
        assert saved.status_code==200,saved.text
        saved_transcript_draft=saved.json()
        assert "proof" not in saved_transcript_draft and "receipt" not in saved_transcript_draft
        transcript_path=source/"family-media"/owner_id.hex/transcript_id.replace("-","")
        # A reviewed voice revision also survives independently of any draft
        # or the expiring recognition receipt.
        uploaded_voice=owner.post(family+"/library/media",files={"file":("unit-voice.wav",transcript_bytes,"audio/wav")})
        assert uploaded_voice.status_code==201,uploaded_voice.text
        unit_voice_id=uploaded_voice.json()["id"]
        unit_voice_root=family+"/library/media/"+unit_voice_id
        voice_draft=owner.post(unit_voice_root+"/transcriptions",json=transcript_request).json()
        reviewed_voice=owner.post(unit_voice_root+"/unit-voice",json={"receipt":voice_draft["receipt"],
            "indexes":[0],"confirm_reviewed":True,"corrections":[{"cue_index":0,"text":"This is a ball."}]})
        assert reviewed_voice.status_code==201,reviewed_voice.text
        voice_revision=reviewed_voice.json()
        unit_voice_list=unit_voice_root+"/unit-voice"
        voice_original=unit_voice_list+"/"+voice_revision["id"]+"/audio?digest="+voice_revision["digest"]
        voice_wav=owner.get(voice_original).content
        assert voice_wav.startswith(b"RIFF")
        second_draft=owner.post(unit_voice_root+"/transcriptions",json={**transcript_request,"start_ms":95000,"end_ms":100000})
        assert second_draft.status_code==200,second_draft.text
        second_review=owner.post(unit_voice_list,json={"receipt":second_draft.json()["receipt"],"indexes":[0],"confirm_reviewed":True})
        assert second_review.status_code==201,second_review.text
        second_revision=second_review.json()
        second_original=unit_voice_list+"/"+second_revision["id"]+"/audio?digest="+second_revision["digest"]
        second_wav=owner.get(second_original).content
        assert second_wav.startswith(b"RIFF") and second_wav!=voice_wav
        unit_voice_path=source/"family-media"/owner_id.hex/unit_voice_id.replace("-","")
        # Before the artifact is assigned to a course, its digest is already
        # part of the complete backup (not just the media table's byte count).
        unit_voice_path.write_bytes(transcript_bytes[:-1]+bytes([transcript_bytes[-1]^1]))
        try:
            with pytest.raises(RecoveryError,match="private reviewed speech original revision"):
                snapshot(source,bundle,source_pg,REVISION,quiesced=True)
        finally:
            unit_voice_path.write_bytes(transcript_bytes)
        voice_brief={**paired_brief,"request_id":str(uuid4()),"unit_objects":[{"page":2,"target":"apple"}],"unit_media":[{"page":1,"media_id":unit_voice_id,
            "sha256":voice_revision["source_sha256"],"label":"Listen to the original audio.",
            "transcripts":[{k:rev[k] for k in ("id","digest")} for rev in (voice_revision,second_revision)]}]}
        with db.transaction() as connection:
            connection.execute("UPDATE authoring_jobs SET created_at=now()-interval '25 hours' WHERE id=%s",(paired_brief["request_id"],))
        queued_voice=owner.post(family+"/paired-reader-authoring-jobs",json=voice_brief)
        assert queued_voice.status_code==202,queued_voice.text
        prepared_voice=queue.claim(allow_model=False)
        queue.succeed(prepared_voice,prepare_family(prepared_voice["request"]),[])
        approved_voice=owner.post(job_path+"/"+voice_brief["request_id"]+"/approve")
        assert approved_voice.status_code==200,approved_voice.text
        voice_child=owner.post(family+"/learners",json={"label":"Synthetic original speech recovery","consent":True}).json()["id"]
        unit_voice_room=owner.post(family+"/learners/"+voice_child+"/classrooms",json={"course_id":approved_voice.json()["course_id"]}).json()
        unit_voice_base="/api/classrooms/"+unit_voice_room["session_id"]
        unit_voice_room=owner.post(unit_voice_base+"/events",json={"event_id":str(uuid4()),"activity_id":"w-read-1","kind":"continue"}).json()
        unit_voice_cues=unit_voice_base+"/source-unit-voice/w-unit-media-1-1"
        unit_voice_audio=unit_voice_base+"/source-media?step_id=w-unit-media-1-1"
        unit_voice_second_cues=unit_voice_base+"/source-unit-voice/w-unit-media-1-2"
        unit_voice_second_audio=unit_voice_base+"/source-media?step_id=w-unit-media-1-2"
        assert owner.get(unit_voice_cues).json()["cues"]==voice_revision["cues"]
        assert owner.get(unit_voice_audio).content==voice_wav
        assert owner.get(unit_voice_second_audio).status_code==404
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        from test_family_caption import caption_fixture
        caption_file=caption_fixture(tmp_path)
        caption_bytes=caption_file.read_bytes()
        caption_upload=owner.post(family+"/library/media",files={"file":(caption_file.name,caption_bytes,"video/webm")})
        assert caption_upload.status_code==201,caption_upload.text
        caption_id=caption_upload.json()["id"]
        caption_root=family+"/library/media/"+caption_id
        extracted=owner.post(caption_root+"/captions",json={"confirm":True,"track":1})
        assert extracted.status_code==200,extracted.text
        captions=extracted.json()
        caption_draft_url=caption_root+"/caption-drafts/1"
        blank_caption={"cue_index":None,"question":"","correct":"","alternate":""}
        saved=owner.put(caption_draft_url,json={"source_sha256":captions["media_sha"],
            "track_sha":captions["track_sha"],"expected_revision":0,
            "draft":{"understanding":{**captions["suggestions"][0],"alternate":""},
                "homework":blank_caption,"additional_checks":[],"additional_teaching_cues":[]}})
        assert saved.status_code==200,saved.text
        saved_caption_draft=saved.json()
        caption_path=source/"family-media"/owner_id.hex/caption_id.replace("-","")
    if shutil.which("ffmpeg") and shutil.which("ffprobe"):
        from test_family_scenes import scene_fixture
        video=scene_fixture(tmp_path)
        video_bytes=video.read_bytes()
        uploaded=owner.post(family+"/library/media",files={"file":(video.name,video_bytes,"video/webm")})
        assert uploaded.status_code==201,uploaded.text
        mid=uploaded.json()["id"]
        scene_root=family+"/library/media/"+mid
        scenes=[]
        for at,color in ((200,"red"),(2200,"blue")):
            preview=owner.post(scene_root+"/scene-preview",json={"confirm":True,"at_ms":at}).json()
            scenes.append({"at_ms":at,"frame_sha":preview["frame_sha"],"description":"The screen is "+color+".",
                "question":f"What color is screen {at}?","correct":color,"alternate":"yellow"})
        scene_draft_url=scene_root+"/visual-draft"
        scene_draft=owner.put(scene_draft_url,json={"source_sha256":preview["media_sha"],"expected_revision":0,
            "draft":{"kind":"scene","scenes":[{**scenes[0],"alternate":""},scenes[1]]}})
        assert scene_draft.status_code==200,scene_draft.text
        saved_scene_draft=scene_draft.json()
        # Advance one already completed synthetic fixture job outside the
        # rolling daily quota; production quota remains unchanged.
        with db.transaction() as connection:
            connection.execute("UPDATE authoring_jobs SET created_at=now()-interval '25 hours' WHERE id=%s",(private_job_id,))
        scene_id=str(uuid4())
        brief={"request_id":scene_id,"media_sha":preview["media_sha"],"understanding":[scenes[0]],
               "homework":scenes[1],"confirm_reviewed":True}
        assert owner.post(scene_root+"/scene-authoring-jobs",json=brief).status_code==202
        scene_job=queue.claim(allow_model=False);queue.succeed(scene_job,prepare_family(scene_job["request"]),[])
        scene_course=owner.post(job_path+"/"+scene_id+"/approve").json()["course_id"]
        scene_room=owner.post(child_path+"/classrooms",json={"course_id":scene_course}).json()
        scene_url="/api/classrooms/"+scene_room["session_id"]
        for kind,choice in (("continue",None),("picture","choice-b")):
            payload={"event_id":str(uuid4()),"activity_id":scene_room["phase"],"kind":kind}
            if choice:payload["choice"]=choice
            scene_room=owner.post(scene_url+"/events",json=payload).json()
        frame_url=scene_url+"/source-scene/0"
        frame_bytes=owner.get(frame_url).content
        assert hashlib.sha256(frame_bytes).hexdigest()==scenes[0]["frame_sha"]
        assert owner.get(scene_url+"/source-scene/1").status_code==404
        video_path=source/"family-media"/owner_id.hex/mid.replace("-","")
    from test_family_image_lesson import original_fixture
    image_file=original_fixture(tmp_path/"recovery-shapes.png")
    reviewed_image_bytes=image_file.read_bytes()
    upload=owner.post(family+"/library/media",files={"file":(image_file.name,reviewed_image_bytes,"image/png")})
    assert upload.status_code==201
    image_id=upload.json()["id"]
    image_root=family+"/library/media/"+image_id
    image_preview=owner.post(image_root+"/image-preview",json={"confirm":True}).json()
    # A draft-only upload must also preserve the exact bytes (not merely size).
    draft_media=owner.post(family+"/library/media",files={"file":("draft-only.png",image_bytes,"image/png")})
    assert draft_media.status_code==201,draft_media.text
    visual_id=draft_media.json()["id"]
    visual_draft_url=family+"/library/media/"+visual_id+"/visual-draft"
    empty={"description":"","question":"","correct":"","alternate":""}
    visual_draft=owner.put(visual_draft_url,json={"source_sha256":hashlib.sha256(image_bytes).hexdigest(),"expected_revision":0,
        "draft":{"kind":"image","reviews":[{**empty,"description":"Unfinished image draft"},empty]}})
    assert visual_draft.status_code==200,visual_draft.text
    saved_visual_draft=visual_draft.json()
    visual_path=source/"family-media"/owner_id.hex/visual_id.replace("-","")

    image_job_id=str(uuid4())
    image_brief={"request_id":image_job_id,"media_sha":image_preview["media_sha"],
        "understanding":[{"description":"The circle is red.","question":"What color is the circle?","correct":"red","alternate":"green"}],
        "homework":{"description":"The square is blue.","question":"Which color is the square?","correct":"blue","alternate":"yellow"},
        "confirm_reviewed":True}
    # Age one completed synthetic fixture rather than alter the daily quota.
    with db.transaction() as connection:
        connection.execute("UPDATE authoring_jobs SET created_at=now()-interval '25 hours' WHERE id=%s",(scene_id if scene_room else private_job_id,))
    assert owner.post(image_root+"/image-authoring-jobs",json=image_brief).status_code==202
    image_job=queue.claim(allow_model=False);queue.succeed(image_job,prepare_family(image_job["request"]),[])
    image_course=owner.post(job_path+"/"+image_job_id+"/approve").json()["course_id"]
    image_room=owner.post(child_path+"/classrooms",json={"course_id":image_course}).json()
    image_url="/api/classrooms/"+image_room["session_id"]
    for kind,choice in (("continue",None),("picture","choice-b")):
        payload={"event_id":str(uuid4()),"activity_id":image_room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        image_room=owner.post(image_url+"/events",json=payload).json()
    image_replay=image_url+"/source-scene/0"
    assert owner.get(image_replay).content==reviewed_image_bytes
    assert owner.get(image_url+"/source-scene/1").status_code==404
    image_path=source/"family-media"/owner_id.hex/image_id.replace("-","")
    before_hash = hashlib.sha256(page.content).hexdigest()
    owner_cookies, other_cookies = dict(owner.cookies), dict(other.cookies)
    owner.close(); other.close()

    # Refuse an active source connection rather than silently dumping writes.
    with psycopg.connect(source_dsn):
        with pytest.raises(RecoveryError, match="Database is in use"):
            snapshot(source, bundle, source_pg, REVISION, quiesced=True)
    # Fail closed if a persisted reference is already missing before backup.
    object_path.unlink()
    with pytest.raises(RecoveryError, match="knowledge object"):
        snapshot(source, bundle, source_pg, REVISION, quiesced=True)
    assert not bundle.exists()
    object_path.write_bytes(object_bytes)
    # Both families have the exact same PDF bytes, but a copy in the published
    # owner's directory does not satisfy the other's unpublished library row.
    other_private_path.unlink()
    with pytest.raises(RecoveryError, match="family-owned reader file"):
        snapshot(source, bundle, source_pg, REVISION, quiesced=True)
    other_private_path.write_bytes(private_pdf)
    # A published lesson pins its owner even if the library row were removed.
    # This is synthetic DB manipulation only, testing the separate pin check.
    with db.transaction() as connection:
        row = connection.execute("DELETE FROM family_readers WHERE id=%s RETURNING *", (private["id"],)).fetchone()
    private_path.unlink()
    with pytest.raises(RecoveryError, match="pinned original-reader"):
        snapshot(source, bundle, source_pg, REVISION, quiesced=True)
    private_path.write_bytes(private_pdf)
    with db.transaction() as connection:
        connection.execute("INSERT INTO family_readers(id,family_id,title,sha256,size,page_count,created_at) VALUES (%(id)s,%(family_id)s,%(title)s,%(sha256)s,%(size)s,%(page_count)s,%(created_at)s)", row)
    # The independent workbook in a published course is a durable pin even
    # if its library index row is absent. An unrelated reader cannot satisfy it.
    with db.transaction() as connection:
        deleted=connection.execute("DELETE FROM family_readers WHERE id=%s RETURNING *",(workbook["id"],)).fetchone()
    workbook_path.unlink()
    with pytest.raises(RecoveryError,match="pinned original-reader"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    workbook_path.write_bytes(workbook_pdf)
    with db.transaction() as connection:
        connection.execute("INSERT INTO family_readers(id,family_id,title,sha256,size,page_count,created_at) VALUES (%(id)s,%(family_id)s,%(title)s,%(sha256)s,%(size)s,%(page_count)s,%(created_at)s)",deleted)
    # Same-size tampering is not detected by library size alone.
    companion_path.write_bytes(companion_bytes[:-1]+bytes([companion_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="pinned family media revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    companion_path.write_bytes(companion_bytes)
    draft_companion_path.write_bytes(image_bytes[:-1]+bytes([image_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="private unit media draft revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    draft_companion_path.write_bytes(image_bytes)
    voice_path.write_bytes(upload_bytes[:-1]+bytes([upload_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="pinned workbook audio revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    voice_path.write_bytes(upload_bytes)
    pupil_path.write_bytes(pupil_bytes[:-1]+bytes([pupil_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="pinned workbook audio revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    pupil_path.write_bytes(pupil_bytes)
    # Distinct file: the old page-reading and workbook pins cannot mask a
    # missing new pupil-activity pin when checking this same-size corruption.
    printed_audio_path.write_bytes(printed_audio_bytes[:-1]+bytes([printed_audio_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="pinned workbook audio revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    printed_audio_path.write_bytes(printed_audio_bytes)
    image_path.write_bytes(reviewed_image_bytes[:-1]+bytes([reviewed_image_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="pinned family media revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    image_path.write_bytes(reviewed_image_bytes)
    if scene_room:
        video_path.write_bytes(video_bytes[:-1]+bytes([video_bytes[-1]^1]))
        with pytest.raises(RecoveryError,match="pinned family media revision"):
            snapshot(source,bundle,source_pg,REVISION,quiesced=True)
        video_path.write_bytes(video_bytes)
    visual_path.write_bytes(image_bytes[:-1]+bytes([image_bytes[-1]^1]))
    with pytest.raises(RecoveryError,match="private visual draft original revision"):
        snapshot(source,bundle,source_pg,REVISION,quiesced=True)
    visual_path.write_bytes(image_bytes)
    if caption_draft_url:
        caption_path.write_bytes(caption_bytes[:-1]+bytes([caption_bytes[-1]^1]))
        with pytest.raises(RecoveryError,match="private caption draft original revision"):
            snapshot(source,bundle,source_pg,REVISION,quiesced=True)
        caption_path.write_bytes(caption_bytes)
    if transcript_draft_url:
        transcript_path.write_bytes(transcript_bytes[:-1]+bytes([transcript_bytes[-1]^1]))
        with pytest.raises(RecoveryError,match="private transcript draft original revision"):
            snapshot(source,bundle,source_pg,REVISION,quiesced=True)
        transcript_path.write_bytes(transcript_bytes)
    from secrets import token_urlsafe,token_hex
    opening={"course_id":"my-toys","invitation":token_urlsafe(32),"opening_proof":token_hex(32)}
    db.create_invitation("my-toys",opening["invitation"])
    with TestClient(create_app(db)) as invite_browser:
        opened=invite_browser.post("/api/classrooms",json=opening)
        assert opened.status_code==201
        invited_room=opened.json()
        invited_cookie=opened.headers["set-cookie"]
    manifest = snapshot(source, bundle, source_pg, REVISION, quiesced=True)
    assert manifest["revision"] == REVISION
    assert verify(bundle) == manifest
    assert {key.split("/")[0] for key in manifest["files"]} == set(ROOTS)
    with pytest.raises(FileExistsError):
        snapshot(source, bundle, source_pg, REVISION, quiesced=True)

    # Negative control: database-only recovery remembers the page and evidence,
    # but cannot supply cached narration/media without the separately stored bytes.
    target_pg.check_target()
    target_pg.run("pg_restore", ["--single-transaction", "--exit-on-error", "--no-owner", "--no-acl", str(bundle / DUMP)])
    empty = assets_at(tmp_path / "empty-assets")
    configure_storage(empty)
    with TestClient(create_app(PostgreSQL(target_dsn))) as negative:
        negative.cookies.update(owner_cookies)
        assert negative.get(class_url).json() == next_room
        assert negative.get(clip_url).status_code == negative.get(media).status_code == 404
        assert negative.get(material_url).status_code == 503
        assert negative.get(page_url).status_code == 409
        assert negative.get(private_page_url).status_code == 409
        assert negative.get(private_room_page).status_code == 409
        assert negative.get(workbook_url).status_code==409
        assert negative.get(printed_page).status_code==409
        assert negative.get(printed_audio_url).status_code==409
        assert not negative.get(printed_url).json()["activity"]["pupil_activity_audio"]["played"]
        assert negative.get(companion_replay).status_code==409
        if unit_caption_room:
            assert negative.get(unit_caption_url).status_code==409
        if unit_voice_room:
            assert negative.get(unit_voice_audio).status_code==409
            assert negative.get(unit_voice_cues).status_code==409
            assert negative.get(voice_original).status_code==409
        if companion_scenes:
            assert negative.get(companion_frames+"0").status_code==409
        assert negative.get(voice_audio_url).status_code==409
        assert not negative.get(voice_url).json()["activity"]["workbook_audio"]["played"]
        assert negative.get(pupil_audio_url).status_code==409
        assert not negative.get(pupil_url).json()["activity"]["pupil_audio"]["played"]
        assert not negative.get(pair_url).json()["paired_available"]
        assert negative.get(image_replay).status_code==404
        assert "caption_review" not in negative.get(image_url).json()
        if scene_room:
            assert negative.get(frame_url).status_code==404
            assert "caption_review" not in negative.get(scene_url).json()
    with pytest.raises(RecoveryError, match="existing objects"):
        restore(bundle, dest, target_pg, quiesced=True)
    assert not dest.exists()
    # Drop only our explicitly named, disposable database and recreate pristine.
    with psycopg.connect(admin, autocommit=True) as con:
        con.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(target_db)))
        con.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target_db)))
    assert restore(bundle, dest, target_pg, quiesced=True) == manifest
    restored_db=PostgreSQL(target_dsn)
    with restored_db.transaction() as connection:
        assert connection.execute("SELECT family_id,attempted_at FROM family_reader_ocr_attempts").fetchall()==[ocr_attempt]
        assert connection.execute("SELECT family_id,duration_ms,attempted_at FROM family_source_asr_attempts").fetchall()==[source_asr_attempt]
    assert staff.session(restored_db,"reviewer",revoked_token) is None
    with restored_db.transaction() as conn:
        account=conn.execute("SELECT credential_hash,revoked_at FROM staff_accounts WHERE id=%s",(named_reviewer["id"],)).fetchone()
        assert account["credential_hash"]==staff.token_hash(named_reviewer["credential"]) and account["revoked_at"]
        record=conn.execute("SELECT submitted_by_staff_id,decided_by_staff_id,review_note FROM course_reviews WHERE id=%s",(staff_review,)).fetchone()
        assert record=={"submitted_by_staff_id":named_editor["id"],"decided_by_staff_id":named_reviewer["id"],"review_note":"Synthetic recovery decision"}
        released=conn.execute("SELECT released_by_staff_id FROM course_review_releases WHERE review_id=%s AND channel='test'",(staff_review,)).fetchone()
        assert released["released_by_staff_id"]==named_reviewer["id"]
    configure_storage(dest)
    # The source directory stays untouched; remove its availability from the
    # app by switching every storage-root env to restored copies.
    with TestClient(create_app(PostgreSQL(target_dsn))) as recovered:
        recovered.cookies.update(owner_cookies)
        resumed_invite=recovered.post("/api/classrooms",json=opening)
        assert resumed_invite.status_code==201 and resumed_invite.json()==invited_room
        assert resumed_invite.headers["set-cookie"]==invited_cookie
        assert recovered.post("/api/classrooms",json={**opening,"opening_proof":token_hex(32)}).status_code==403
        restored_learner=next(c for c in recovered.get(family+"/learners").json()["learners"] if c["id"]==child["id"])
        assert restored_learner["local_speech_consent"] and restored_learner["private_speech_consent"] and not restored_learner["media_consent"]
        assert recovered.post("/api/family/classrooms/"+private_room["session_id"]+"/private-speech-ticket",
                              json={"activity_id":private_room["activity"]["id"]}).status_code==403
        assert recovered.get(class_url).json() == next_room
        assert hashlib.sha256(recovered.get(page_url).content).hexdigest() == before_hash
        assert recovered.get(clip_url).content == clip_bytes
        assert recovered.get(media).content == upload_bytes
        assert recovered.get(material_url).content == image_bytes
        assert recovered.get(private_page_url).content == private_page_bytes
        assert recovered.get(private_room_page).content == private_page_bytes
        assert recovered.get(scan_text_url).json()==scan_text
        assert recovered.get(scan_page_url).content==scan_png
        assert recovered.get(retake_url).json()==retake
        assert recovered.get(image_url).json()==image_room
        assert recovered.get(image_replay).content==reviewed_image_bytes
        assert recovered.get(image_url+"/source-scene/1").status_code==404
        if scene_room:
            assert recovered.get(scene_url).json()==scene_room
            assert recovered.get(frame_url).content==frame_bytes
            assert recovered.get(scene_url+"/source-scene/1").status_code==404
        assert recovered.get(paired_url).json()==paired_room
        assert recovered.get(workbook_url).content==workbook_png
        assert recovered.get(printed_url).json()==printed_room
        assert recovered.get(printed_page).content==printed_png
        assert recovered.get(printed_audio_url).content==printed_audio.content
        assert recovered.get(printed_url).json()["activity"]["pupil_activity_audio"]["played"]
        printed_skip=recovered.post(printed_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-pupil-activity-2","kind":"pupil_activity_skip"}).json()
        assert printed_skip["phase"]=="w-understanding" and printed_skip["pupil_activity_progress"]["unverified"]==1
        assert printed_skip["workbook_progress"]["attempted"]==0
        assert recovered.get(printed_page).status_code==404
        assert recovered.get(printed_audio_url).status_code==404
        assert recovered.get(companion_url).json()==companion_room
        assert recovered.get(companion_replay).content==companion_bytes
        if unit_voice_room:
            assert recovered.get(unit_voice_base).json()==unit_voice_room
            assert recovered.get(unit_voice_cues).json()["cues"]==voice_revision["cues"]
            assert recovered.get(unit_voice_audio).content==voice_wav
            assert {r["id"]:r for r in recovered.get(unit_voice_list).json()["revisions"]}=={r["id"]:r for r in (voice_revision,second_revision)}
            assert recovered.get(voice_original).content==voice_wav
            assert recovered.get(second_original).content==second_wav
            assert recovered.get(unit_voice_second_audio).status_code==404
            current=recovered.post(unit_voice_base+"/events",json={"event_id":str(uuid4()),"activity_id":unit_voice_room["phase"],"kind":"continue"}).json()
            assert current["phase"]=="w-unit-media-1-2" and current["activity"]["unit_voice_segment"]=={"index":2,"total":2}
            assert recovered.get(unit_voice_audio).status_code==404
            assert recovered.get(unit_voice_second_audio).content==second_wav
            assert recovered.get(unit_voice_second_cues).json()["cues"]==second_revision["cues"]
            for kind,choice in (("continue",None),("continue",None),("picture","choice-a")):
                payload={"event_id":str(uuid4()),"activity_id":current["phase"],"kind":kind}
                if choice:payload["choice"]=choice
                response=recovered.post(unit_voice_base+"/events",json=payload)
                assert response.status_code==200,response.text
                current=response.json()
            assert current["phase"]=="w-unit-object-2" and current["activity"]["unit_object"]=={"page":2,"word":"apple"}
            observed=recovered.post(unit_voice_base+"/events",json={"event_id":str(uuid4()),"activity_id":current["phase"],
                "kind":"vision","choice":"apple","confidence":.85,"source":"local"}).json()
            assert observed["phase"]=="w-workbook-1" and observed["result"]=="unit_object_observed"
            assert [e["result"] for e in observed["evidence"]]==["reading_viewed","media_viewed","media_viewed","reading_viewed","comprehension_correct","unit_object_observed"]
        if unit_caption_room:
            assert recovered.get(unit_caption_base).json()==unit_caption_room
            assert recovered.get(unit_caption_url).json()=={"cues":unit_caption_pin["captions"]["cues"]}
            assert recovered.get(unit_caption_base+"/source-media?step_id=w-unit-media-2").content==unit_caption_bytes
            assert recovered.get(unit_caption_base+"/source-unit-captions/w-unit-media-1").status_code==404
        for i,scene in enumerate(companion_scenes):
            response=recovered.get(companion_frames+str(i))
            assert response.status_code==200 and hashlib.sha256(response.content).hexdigest()==scene["frame_sha"]
        resumed=recovered.post(companion_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-unit-media-1","kind":"continue"}).json()
        assert resumed["phase"]=="w-read-2" and resumed["result"]=="media_viewed"
        assert resumed["activity"]["reader_vocabulary"]==[{"phrase":"table","explanation":"A piece of furniture."}]
        assert "A place to learn." not in str(resumed)
        assert recovered.get(companion_replay).status_code==404
        if companion_scenes:
            assert recovered.get(companion_frames+"0").status_code==404
        assert recovered.get(pupil_url).json()==pupil_room
        assert recovered.get(pupil_audio_url).content==pupil_bytes
        pupil_continue=recovered.post(pupil_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-read-1","kind":"continue"}).json()
        assert pupil_continue["phase"]=="w-read-2" and pupil_continue["result"]=="reading_viewed"
        assert len([e for e in pupil_continue["evidence"] if e["result"]=="pupil_audio_completed"])==1
        assert recovered.get(voice_url).json()==voice_room
        assert recovered.get(voice_audio_url).content==upload_bytes
        voice_attempt=recovered.post(voice_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-workbook-1","kind":"workbook_attempt"}).json()
        assert voice_attempt["phase"]=="w-workbook-2" and voice_attempt["result"]=="workbook_attempted"
        assert len([e for e in voice_attempt["evidence"] if e["result"]=="workbook_audio_completed"])==1
        assert recovered.get(scan_room_url).json()==scan_room
        assert recovered.get(scan_workbook_url).content==scan_workbook_png
        attempted=recovered.post(scan_room_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-workbook","kind":"workbook_attempt"}).json()
        assert attempted["evidence"][-1]["result"]=="workbook_attempted"
        assert recovered.post(paired_url+"/events",json=first_attempt).json()==paired_room
        assert recovered.get(pair_url).json()==pair
        assert recovered.get(draft_url).json()==saved_draft
        assert recovered.get(reader_draft_url).json()==saved_reader_draft
        assert recovered.get(visual_draft_url).json()==saved_visual_draft
        if caption_draft_url:
            assert recovered.get(caption_draft_url).json()==saved_caption_draft
            assert recovered.post(caption_root+"/captions",json={"confirm":True,"track":1}).json()==captions
        if transcript_draft_url:
            assert recovered.get(transcript_draft_url).json()==saved_transcript_draft
            replay=recovered.post(transcript_root+"/transcriptions",json=transcript_request).json()
            assert replay["track_sha"]==transcript["track_sha"] and replay["media_sha"]==transcript["media_sha"]
        if scene_room:
            assert recovered.get(scene_draft_url).json()==saved_scene_draft
        assert (dest / "objects" / object_digest[:2] / object_digest).read_bytes() == object_bytes
        same = recovered.post(class_url + "/events", json=event)
        assert same.status_code == 200 and same.json() == next_room
        assert len([e for e in same.json()["evidence"] if e["result"] == "reading_viewed"]) == 1
        recovered.cookies.clear(); recovered.cookies.update(other_cookies)
        assert recovered.get(page_url).status_code == recovered.get(media).status_code == 404
        assert recovered.get(private_page_url).status_code == recovered.get(private_room_page).status_code == 404
        assert recovered.get(workbook_url).status_code==recovered.get(pair_url).status_code==404
        assert recovered.get(printed_url).status_code==recovered.get(printed_page).status_code==404
        assert recovered.get(companion_replay).status_code==404
        assert recovered.get(draft_url).status_code==404
        assert recovered.get(reader_draft_url).status_code==404
        assert recovered.get(visual_draft_url).status_code==404
        if caption_draft_url:
            assert recovered.get(caption_draft_url).status_code==404
        if transcript_draft_url:
            assert recovered.get(transcript_draft_url).status_code==404
        if unit_voice_room:
            assert recovered.get(unit_voice_list).status_code==404
            assert recovered.get(voice_original).status_code==404
            assert recovered.get(unit_voice_cues).status_code==404
        if scene_room:
            assert recovered.get(scene_draft_url).status_code==404
        assert recovered.get(voice_url).status_code==404
        assert recovered.get(scan_text_url).status_code==recovered.get(scan_page_url).status_code==404
        assert recovered.get(scan_workbook_url).status_code==404
        assert recovered.get(retake_url).status_code==404
        assert recovered.get(image_replay).status_code==404
        if scene_room:
            assert recovered.get(frame_url).status_code==404
    with pytest.raises(RecoveryError, match="existing objects"):
        restore(bundle, tmp_path / "second-target", target_pg, quiesced=True)

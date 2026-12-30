"""Synthetic, independently revised pupil/workbook documents; no publisher material."""
from copy import deepcopy
from uuid import UUID

from test_main import database
from test_family_library import guardian_client
from test_private_reading import pdf_bytes, private_env
from family import COOKIE, digest
from reader_storage import revision_path

ROOT = "/api/family/library"


def test_matching_unit_sources_are_separate_immutable_and_private(database, monkeypatch, tmp_path):
    private_env(monkeypatch, tmp_path)
    a, b = guardian_client(database), guardian_client(database)

    def upload(client, title, lines):
        data = pdf_bytes(lines)
        r = client.post(ROOT + "/readers", data={"title": title, "rights": "true"},
                        files={"file": ("synthetic.pdf", data, "application/pdf")})
        assert r.status_code == 201, r.text
        return r.json(), data

    # Physical page three corresponds to printed page six. These are entirely
    # synthetic pages; the known ISBN pair is metadata for the regression.
    pupil, _ = upload(a, "Synthetic pupil fixture", ["Introduction", "Introduction continued",
                         "Unit 1 Our new school", "A blue door."])
    wrong, _ = upload(a, "Synthetic wrong unit", ["Unit 5 Happy birthday", "Five balloons."])
    workbook, workbook_data = upload(a, "Synthetic workbook fixture",
                                     ["1 Our new school", "Choose the blue door."])
    foreign, _ = upload(b, "Other family's PDF", ["Unit 1 Our new school"])
    def role(reader, isbn, first, last, printed, coverage="partial"):
        return {"reader_id": reader["id"], "series": "Power Up", "edition": "second", "level": "1",
                "isbn": isbn, "first_page": first, "last_page": last, "printed_first_page": printed,
                "coverage": coverage, "confirm_reviewed": True}
    body = {"unit_number": 1, "unit_title": "Our new school",
            "pupil_book": role(pupil, "9781009810029", 3, 4, 6),
            "activity_book": role(wrong, "9781009810081", 1, 2, 56)}
    url = ROOT + "/unit-sources"
    # Correct role ISBNs are insufficient when actual PDF unit is wrong.
    assert a.post(url, json=body).status_code == 422
    assert not a.get(url).json()["items"]
    body["activity_book"] = role(workbook, "9781009810081", 1, 2, 6)
    for changes in ({"edition": "original"}, {"level": "2"}, {"isbn": "9781009810029"},
                    {"isbn": "9781009810082"}, {"first_page": 2}, {"last_page": 3},
                    {"confirm_reviewed": False}, {"reader_id": pupil["id"]}):
        malformed = {**body, "activity_book": {**body["activity_book"], **changes}}
        assert a.post(url, json=malformed).status_code == 422
    mismatched_page = deepcopy(body)
    mismatched_page["pupil_book"]["first_page"] = 1
    assert a.post(url, json=mismatched_page).status_code == 422
    assert a.post(url, json={**body, "activity_book":{**body["activity_book"],"reader_id":foreign["id"]}}).status_code == 404
    assert b.post(url, json=body).status_code == 404
    missing = a.post(url, json={**body, "activity_book":None})
    assert missing.status_code == 201, missing.text
    assert missing.json()["availability"] == {"pupil_book":"available", "activity_book":"not_provided"}
    assert missing.json()["manifest"]["original_exercises_verified"] is False
    result = a.post(url, json=body)
    assert result.status_code == 201, result.text
    pair = result.json()
    assert pair["paired_available"] and pair["manifest"]["coverage"] == "incomplete_or_partial"
    assert pair["manifest"]["pupil_book"]["first_page"] == 3
    assert pair["manifest"]["pupil_book"]["printed_first_page"] == 6
    assert pair["manifest"]["activity_book"]["sha256"] != pair["manifest"]["pupil_book"]["sha256"]
    assert pair["manifest"]["activity_book"]["role"] == "activity_book"
    assert pair["manifest"]["original_exercises_verified"] is False
    assert a.post(url, json=body).json() == pair
    assert b.get(url).json()["items"] == []
    assert b.get(url + "/" + pair["id"]).status_code == 404
    assert a.get(url + "/" + pair["id"]).json() == pair

    # An independently uploaded revision creates a distinct manifest, never
    # changes the earlier one, even if title, ISBN and unit match.
    newer, _ = upload(a, "Synthetic workbook fixture", ["Unit 1 Our new school", "Choose the red chair."])
    new_pair = a.post(url, json={**body,"activity_book":{**body["activity_book"],"reader_id":newer["id"]}}).json()
    assert new_pair["digest"] != pair["digest"]
    assert new_pair["manifest"]["activity_book"]["sha256"] == newer["sha256"]
    assert a.get(url + "/" + pair["id"]).json() == pair
    with database.transaction() as db:
        fid = db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",
                         (digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        assert db.execute("SELECT count(*) AS n FROM family_courses").fetchone()["n"] == 0
        assert db.execute("SELECT count(*) AS n FROM authoring_jobs").fetchone()["n"] == 0
    path = revision_path(workbook["sha256"], UUID(str(fid)))
    path.unlink()
    checked = a.get(url + "/" + pair["id"]).json()
    assert checked["availability"] == {"pupil_book":"available","activity_book":"unavailable"}
    assert not checked["paired_available"] and checked["manifest"] == pair["manifest"]
    assert a.get(url + "/" + new_pair["id"]).json()["paired_available"]
    path.write_bytes(workbook_data)
    assert a.get(url + "/" + pair["id"]).json() == pair


def test_unit_source_migration_preserves_existing_reader(database, monkeypatch, tmp_path):
    private_env(monkeypatch, tmp_path)
    # Simulate a disposable schema at 022; never touch an installed database.
    with database.transaction() as db:
        db.execute("DROP TABLE family_unit_drafts")
        db.execute("DROP TABLE family_unit_sources")
        db.execute("DELETE FROM study_schema_migrations WHERE filename IN ('023_family_unit_sources.sql','027_family_unit_drafts.sql')")
    a = guardian_client(database)
    contents = pdf_bytes(["Unit 1 Our new school"])
    reader = a.post(ROOT+"/readers", data={"title":"Existing original","rights":"true"},
                    files={"file":("synthetic.pdf",contents,"application/pdf")}).json()
    before = a.get(ROOT+"/readers").json()
    database.migrate()
    database.migrate()
    assert a.get(ROOT+"/readers").json() == before
    assert a.get(ROOT+"/unit-sources").json() == {"items":[]}
    assert a.get(ROOT+"/readers/"+reader["id"]+"/text/1").json()["text"] == "Unit 1 Our new school"

import io
import wave

import pytest
from fastapi import HTTPException

from assets import inspect_material, references


def test_valid_wav_and_reject_untrusted_formats():
    buffer=io.BytesIO()
    with wave.open(buffer,"wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(b"\x00"*100)
    assert inspect_material(buffer.getvalue())==("audio","audio/wav")
    with pytest.raises(HTTPException):
        inspect_material(b"<svg onload='danger'/>")


def test_reference_scan_only_valid_immutable_ids():
    valid="asset-"+"a"*64
    assert list(references({"steps":[{"asset_id":valid,"audio_asset_id":"../etc"}]}))==[valid]

def test_approved_wav_requires_exact_transcript_and_is_not_for_scored_listening():
    from types import SimpleNamespace
    from assets import validate_material_refs
    asset="asset-"+"a"*64
    approved={"kind":"audio","status":"approved","transcript":"This is a ball."}
    db=SimpleNamespace(execute=lambda *_:SimpleNamespace(fetchone=lambda:approved))
    def draft(prompt, stage):
        activity={"prompt":prompt,"audio_asset_id":asset}
        return SimpleNamespace(model_dump=lambda **_:{"activities":{},"workflow":[{"kind":stage,**activity}]})
    validate_material_refs(db,draft("This is a ball.","demo"))
    with pytest.raises(HTTPException):
        validate_material_refs(db,draft("This is a car.","demo"))
    with pytest.raises(HTTPException):
        validate_material_refs(db,draft("This is a ball.","listening"))
    approved["status"]="pending"
    with pytest.raises(HTTPException):
        validate_material_refs(db,draft("This is a ball.","demo"))

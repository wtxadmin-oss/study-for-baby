"""Quiesced, local-only Study for Baby backup/restore (not a cloud sync service)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timezone

ROOTS = ("objects", "family-media", "open-readers", "narration", "materials")
SCHEMA = 1
DUMP = "database.dump"
MANIFEST = "manifest.json"
REVISION = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?\Z")
SOURCE_DB = re.compile(r"(?:study_for_baby|sfb_[a-z0-9_]+)\Z")
RESTORE_DB = re.compile(r"(?:study_for_baby_restore_|sfb_restore_)[a-z0-9_]+\Z")
USER = re.compile(r"[A-Za-z0-9_-]+\Z")


class RecoveryError(RuntimeError):
    pass


def checked_path(value: str | Path, *, existing: bool = True) -> Path:
    path = Path(os.path.abspath(value))
    if os.name == "nt" and path.drive.lower() != "e:":
        raise RecoveryError("Windows backup assets and bundles must remain on E:.")
    # Check each ancestor before resolving anything; a symlink/junction could
    # redirect a seemingly safe path to unrelated private directories.
    for item in reversed((path, *path.parents)):
        if item.is_symlink() or (hasattr(item, "is_junction") and item.is_junction()):
            raise RecoveryError(f"Symbolic link or junction refused: {item.name}")
    if existing and not path.is_dir():
        raise RecoveryError("Required directory is missing.")
    return path


def separate_paths(left: Path, right: Path) -> None:
    if left == right or left in right.parents or right in left.parents:
        raise RecoveryError("Asset root and bundle cannot overlap.")


def safe_relative(name: str) -> tuple[str, ...]:
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise RecoveryError("Invalid relative asset path.")
    parts = name.split("/")
    if len(parts) < 2 or parts[0] not in ROOTS or any(p in ("", ".", "..") for p in parts):
        raise RecoveryError("Invalid relative asset path.")
    if PurePosixPath(name).is_absolute() or any(any(ord(c) < 32 for c in p) for p in parts):
        raise RecoveryError("Invalid relative asset path.")
    return tuple(parts)


def fingerprint(path: Path) -> dict:
    if path.is_symlink() or path.is_junction() or not stat.S_ISREG(path.lstat().st_mode):
        raise RecoveryError("Only regular files may be backed up.")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    if path.stat().st_size != size:
        raise RecoveryError("File changed during snapshot.")
    return {"sha256": digest.hexdigest(), "size": size}


def inventory(root: Path) -> dict:
    result = {}
    folded = set()
    for folder in ROOTS:
        start = root / folder
        checked_path(start)
        for directory, dirs, files in os.walk(start, followlinks=False):
            directory = Path(directory)
            for name in dirs:
                child = directory / name
                if child.is_symlink() or child.is_junction() or not child.is_dir():
                    raise RecoveryError("Linked asset directory refused.")
            for name in files:
                path = directory / name
                relative = path.relative_to(root).as_posix()
                safe_relative(relative)
                if relative.casefold() in folded:
                    raise RecoveryError("Case-conflicting asset paths refused.")
                folded.add(relative.casefold())
                result[relative] = fingerprint(path)
    return dict(sorted(result.items()))


def copy_inventory(source: Path, target: Path, files: dict) -> None:
    for folder in ROOTS:
        (target / folder).mkdir()
    for relative, expected in files.items():
        parts = safe_relative(relative)
        original = source.joinpath(*parts)
        destination = target.joinpath(*parts)
        if fingerprint(original) != expected:
            raise RecoveryError("Asset changed while copying.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive create: never overwrite a source or an existing target.
        with original.open("rb") as src, destination.open("xb") as dst:
            shutil.copyfileobj(src, dst, 1024 * 1024)
        if fingerprint(destination) != expected:
            raise RecoveryError("Copied asset failed verification.")
    if inventory(target) != files:
        raise RecoveryError("Copied asset inventory mismatch.")


def new_directory(path: Path) -> None:
    checked_path(path.parent)
    # mkdir is atomic with respect to an existing output path.
    path.mkdir(mode=0o700, exist_ok=False)


def metadata(bundle: Path) -> dict:
    file = bundle / MANIFEST
    fingerprint(file)
    if file.stat().st_size > 64 * 1024 * 1024:
        raise RecoveryError("Manifest too large.")
    try:
        doc = json.loads(file.read_text(encoding="utf-8"))
        if (not isinstance(doc, dict) or set(doc) != {"schema", "created_at", "revision", "roots", "dump", "files"}
                or doc["schema"] != SCHEMA or doc["roots"] != list(ROOTS)
                or not REVISION.fullmatch(doc["revision"]) or not isinstance(doc["files"], dict)):
            raise RecoveryError("Unsupported recovery manifest.")
        datetime.fromisoformat(doc["created_at"])
        for relative in doc["files"]:
            safe_relative(relative)
        for record in (*doc["files"].values(), doc["dump"]):
            if (not isinstance(record, dict) or set(record) != {"sha256", "size"}
                    or not isinstance(record["size"], int) or isinstance(record["size"], bool) or record["size"] < 0
                    or not re.fullmatch(r"[a-f0-9]{64}", record["sha256"])):
                raise RecoveryError("Invalid manifest fingerprint.")
    except (ValueError, KeyError, TypeError) as exc:
        raise RecoveryError("Invalid recovery manifest.") from exc
    return doc


def verify(bundle: Path) -> dict:
    bundle = checked_path(bundle)
    if {p.name for p in bundle.iterdir()} != {MANIFEST, DUMP, "assets"}:
        raise RecoveryError("Incomplete or unexpected bundle entries.")
    doc = metadata(bundle)
    if fingerprint(bundle / DUMP) != doc["dump"]:
        raise RecoveryError("Database dump hash mismatch.")
    assets = checked_path(bundle / "assets")
    if {p.name for p in assets.iterdir()} != set(ROOTS) or inventory(assets) != doc["files"]:
        raise RecoveryError("Asset inventory or hash mismatch.")
    return doc


class Postgres:
    def __init__(self, binary: Path, port: int, database: str, user: str, *, restore: bool = False):
        # Use explicit literal loopback; no DSN, host aliases, PG service files,
        # inherited PGHOSTADDR or connection options that could redirect us.
        if not 1024 <= port <= 65535 or not (RESTORE_DB if restore else SOURCE_DB).fullmatch(database):
            raise RecoveryError("Invalid isolated PostgreSQL port/database name.")
        if not USER.fullmatch(user):
            raise RecoveryError("Invalid PostgreSQL user name.")
        self.binary = binary
        self.connection = ["-h", "127.0.0.1", "-p", str(port), "-U", user, "-d", database, "-w"]
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("PG") or k.upper() in ("PGPASSWORD", "PGPASSFILE")}
        self.env["PGCONNECT_TIMEOUT"] = "4"
        self.database = database

    def run(self, executable: str, args: list[str], *, connects: bool = True) -> str:
        tool = self.binary / (executable + (".exe" if os.name == "nt" else ""))
        try:
            result = subprocess.run([str(tool), *self.connection] + args if connects else [str(tool), *args],
                                    env=self.env, capture_output=True, check=True, text=True,
                                    encoding="utf-8", errors="replace")
            return result.stdout.strip()
        except (OSError, subprocess.CalledProcessError) as exc:
            # Never echo subprocess arguments, connection strings or user data.
            raise RecoveryError(f"{executable} failed; inspect the isolated PostgreSQL server locally.") from exc

    def query(self, sql: str) -> str:
        return self.run("psql", ["-X", "-A", "-t", "-v", "ON_ERROR_STOP=1", "-c", sql])

    def quiet(self) -> None:
        if self.query("SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid()") != "0":
            raise RecoveryError("Database is in use; stop the application and other connections before recovery.")

    def check_source(self) -> None:
        if self.query("SELECT to_regclass('public.study_schema_migrations') IS NOT NULL") != "t":
            raise RecoveryError("Source does not contain the Study for Baby schema.")
        self.quiet()

    def check_target(self) -> None:
        if not RESTORE_DB.fullmatch(self.database):
            raise RecoveryError("Restore requires an explicitly named clean restore database.")
        # Refuse any non-system schema or user object, including non-table objects.
        if self.query("SELECT count(*) FROM pg_namespace WHERE nspname NOT IN ('public','pg_catalog','information_schema') AND nspname NOT LIKE 'pg_%'") != "0":
            raise RecoveryError("Restore database contains an existing schema.")
        if self.query("SELECT count(*) FROM pg_depend WHERE refclassid='pg_namespace'::regclass AND refobjid='public'::regnamespace") != "0":
            raise RecoveryError("Restore database contains existing objects.")
        self.quiet()


    def check_references(self, files: dict) -> None:
        """Cross-check durable asset references, not just whatever files exist."""
        raw = self.query("""SELECT json_build_object(
            'media', (SELECT COALESCE(json_agg(json_build_array(family_id,id,size)), '[]'::json) FROM public.family_media),
            'pinned_media', (SELECT COALESCE(json_agg(json_build_array(
                f.family_id,f.source_snapshot->>'media_owner',f.source_snapshot->>'media_id',
                f.source_snapshot->>'media_sha',f.source_snapshot->'size',f.source_snapshot->>'mime',m.id,m.size,m.mime)), '[]'::json)
                FROM public.family_courses f LEFT JOIN public.family_media m
                ON m.family_id=f.family_id AND m.id::text=f.source_snapshot->>'media_id'
                WHERE f.source_snapshot->>'media_sha' IS NOT NULL),
            'unit_media', (SELECT COALESCE(json_agg(json_build_array(
                f.family_id,f.source_snapshot->>'reader_owner',pin.value->>'media_id',
                pin.value->>'sha256',pin.value->'size',pin.value->>'mime',m.id,m.size,m.mime)), '[]'::json)
                FROM public.family_courses f CROSS JOIN LATERAL jsonb_each(
                    CASE WHEN jsonb_typeof(f.source_snapshot->'unit_media_pins')='object'
                    THEN f.source_snapshot->'unit_media_pins' ELSE '{}'::jsonb END) pin
                LEFT JOIN public.family_media m ON m.family_id=f.family_id AND m.id::text=pin.value->>'media_id'),
            'workbook_audio', (SELECT COALESCE(json_agg(json_build_array(
                f.family_id,f.source_snapshot->>'reader_owner',pin.value->>'media_id',
                pin.value->>'sha256',pin.value->'size',pin.value->>'mime',m.id,m.size,m.mime)), '[]'::json)
                FROM public.family_courses f CROSS JOIN LATERAL (SELECT value FROM jsonb_each(
                    CASE WHEN jsonb_typeof(f.source_snapshot->'workbook_audio_pins')='object'
                    THEN f.source_snapshot->'workbook_audio_pins' ELSE '{}'::jsonb END)
                    UNION ALL SELECT value FROM jsonb_each(
                    CASE WHEN jsonb_typeof(f.source_snapshot->'pupil_audio_pins')='object'
                    THEN f.source_snapshot->'pupil_audio_pins' ELSE '{}'::jsonb END)
                    UNION ALL SELECT value FROM jsonb_each(
                    CASE WHEN jsonb_typeof(f.source_snapshot->'pupil_activity_audio_pins')='object'
                    THEN f.source_snapshot->'pupil_activity_audio_pins' ELSE '{}'::jsonb END)) pin
                LEFT JOIN public.family_media m ON m.family_id=f.family_id AND m.id::text=pin.value->>'media_id'),
            'objects', (SELECT COALESCE(json_agg(json_build_array(object_key,sha256,size_bytes)), '[]'::json) FROM public.knowledge_documents),
            'materials', (SELECT COALESCE(json_agg(json_build_array(id,size_bytes)), '[]'::json) FROM public.teaching_materials),
            'readers', (SELECT COALESCE(json_agg(json_build_array(activity->>'reader_id',activity->>'reader_sha',
                    f.family_id,f.source_snapshot->>'reader_owner',
                    CASE WHEN activity->>'reader_id'='family-workbook' THEN f.source_snapshot->'workbook'->>'sha256'
                    ELSE f.source_snapshot->>'reader_sha' END)), '[]'::json)
                FROM public.course_versions v LEFT JOIN public.family_courses f USING(course_id,version)
                CROSS JOIN LATERAL jsonb_array_elements(
                    CASE WHEN jsonb_typeof(v.definition->'workflow')='array' THEN v.definition->'workflow' ELSE '[]'::jsonb END) activity
                WHERE activity->>'reader_sha' IS NOT NULL)
        )""")
        rows = json.loads(raw)
        for family, asset, size in rows["media"]:
            filename = f"family-media/{family.replace('-', '')}/{asset.replace('-', '')}"
            if files.get(filename, {}).get("size") != size:
                raise RecoveryError("Referenced family media is missing or has a mismatching size.")
        for owner,snapshot_owner,asset,digest,size,mime,registered,registered_size,registered_mime in rows["pinned_media"]+rows["unit_media"]:
            if (owner!=snapshot_owner or not asset or not re.fullmatch(r"[a-f0-9-]{36}",asset)
                    or not digest or not re.fullmatch(r"[a-f0-9]{64}",digest)
                    or type(size) is not int or not 0<size<=30*1024*1024
                    or mime not in {"video/mp4","video/webm","audio/wav","audio/mpeg","image/jpeg","image/png","image/webp"}):
                raise RecoveryError("A pinned family media source has invalid ownership or metadata.")
            # Deliberately deleted media remains unavailable, not reconstructed.
            if registered is None:
                continue
            key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
            if registered_size!=size or registered_mime!=mime or files.get(key)!={"sha256":digest,"size":size}:
                raise RecoveryError("A pinned family media revision is missing or damaged.")
        if self.query("SELECT to_regclass('public.family_unit_drafts') IS NOT NULL") == "t":
            companion_drafts=json.loads(self.query("""SELECT COALESCE(json_agg(json_build_array(
                s.family_id, pin->>'media_id', pin->>'sha256', m.id, m.size, m.mime)), '[]'::json)
                FROM public.family_unit_drafts d JOIN public.family_unit_sources s ON s.id=d.manifest_id
                CROSS JOIN LATERAL jsonb_array_elements(CASE WHEN jsonb_typeof(d.draft->'unit_media')='array'
                    THEN d.draft->'unit_media' ELSE '[]'::jsonb END) pin
                LEFT JOIN public.family_media m ON m.family_id=s.family_id AND m.id::text=pin->>'media_id'"""))
            for owner,asset,digest,registered,size,mime in companion_drafts:
                if not owner or not asset or not re.fullmatch(r"[a-f0-9-]{36}",asset) or not digest or not re.fullmatch(r"[a-f0-9]{64}",digest):
                    raise RecoveryError("A private unit media draft has invalid source identity.")
                if registered is None:
                    continue
                if mime not in {"video/mp4","video/webm","audio/wav","audio/mpeg","image/jpeg","image/png","image/webp"} or type(size) is not int:
                    raise RecoveryError("A private unit media draft has invalid source type.")
                key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
                if files.get(key)!={"sha256":digest,"size":size}:
                    raise RecoveryError("A private unit media draft revision is missing or damaged.")
        # An unpublished visual draft still pins a specific original byte
        # revision. Earlier databases do not have this additive table.
        if self.query("SELECT to_regclass('public.family_visual_drafts') IS NOT NULL") == "t":
            visual_rows=json.loads(self.query("""SELECT COALESCE(json_agg(json_build_array(
                m.family_id,d.asset_id,d.source_sha256,m.size,m.mime,d.kind)), '[]'::json)
                FROM public.family_visual_drafts d LEFT JOIN public.family_media m ON m.id=d.asset_id"""))
            for owner,asset,digest,size,mime,kind in visual_rows:
                if not owner or not asset or not digest or not re.fullmatch(r"[a-f0-9]{64}",digest) or type(size) is not int:
                    raise RecoveryError("A private visual draft has invalid source ownership.")
                if (kind=="image" and mime not in {"image/jpeg","image/png","image/webp"} or
                        kind=="scene" and mime not in {"video/mp4","video/webm"} or kind not in {"image","scene"}):
                    raise RecoveryError("A private visual draft has invalid source type.")
                key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
                if files.get(key)!={"sha256":digest,"size":size}:
                    raise RecoveryError("A private visual draft original revision is missing or damaged.")
        # A caption draft is also a private, unpublished pinned original.
        if self.query("SELECT to_regclass('public.family_caption_drafts') IS NOT NULL") == "t":
            caption_rows=json.loads(self.query("""SELECT COALESCE(json_agg(json_build_array(
                m.family_id,d.asset_id,d.source_sha256,m.size,m.mime,d.track,d.track_sha)), '[]'::json)
                FROM public.family_caption_drafts d LEFT JOIN public.family_media m ON m.id=d.asset_id"""))
            for owner,asset,digest,size,mime,track,track_sha in caption_rows:
                if (not owner or not asset or not digest or not re.fullmatch(r"[a-f0-9]{64}",digest)
                        or type(size) is not int or mime not in {"video/mp4","video/webm"}
                        or type(track) is not int or not 0<=track<=7 or not track_sha
                        or not re.fullmatch(r"[a-f0-9]{64}",track_sha)):
                    raise RecoveryError("A private caption draft has invalid source identity.")
                key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
                if files.get(key)!={"sha256":digest,"size":size}:
                    raise RecoveryError("A private caption draft original revision is missing or damaged.")
        if self.query("SELECT to_regclass('public.family_transcript_drafts') IS NOT NULL") == "t":
            transcript_rows=json.loads(self.query("""SELECT COALESCE(json_agg(json_build_array(
                m.family_id,d.asset_id,d.source_sha256,m.size,m.mime,d.track,d.track_sha,d.selection)), '[]'::json)
                FROM public.family_transcript_drafts d LEFT JOIN public.family_media m ON m.id=d.asset_id"""))
            for owner,asset,digest,size,mime,track,track_sha,selection in transcript_rows:
                if (not owner or not asset or not digest or not re.fullmatch(r"[a-f0-9]{64}",digest)
                        or type(size) is not int or mime not in {"audio/wav","audio/mpeg","video/mp4","video/webm"}
                        or type(track) is not int or not 0<=track<=7 or not track_sha
                        or not re.fullmatch(r"[a-f0-9]{64}",track_sha) or not selection
                        or not re.fullmatch(r"full|[0-9]{1,7}-[0-9]{1,7}(?:_[0-9]{1,7}-[0-9]{1,7}){0,2}",selection)):
                    raise RecoveryError("A private transcript draft has invalid source identity.")
                key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
                if files.get(key)!={"sha256":digest,"size":size}:
                    raise RecoveryError("A private transcript draft original revision is missing or damaged.")
        if self.query("SELECT to_regclass('public.family_unit_voice') IS NOT NULL") == "t":
            voice_rows=json.loads(self.query("""SELECT COALESCE(json_agg(json_build_array(
                m.family_id,v.asset_id,v.source_sha256,m.size,m.mime,v.digest,v.snapshot)), '[]'::json)
                FROM public.family_unit_voice v LEFT JOIN public.family_media m ON m.id=v.asset_id"""))
            for owner,asset,digest,size,mime,review_digest,snapshot in voice_rows:
                if (not owner or not asset or not digest or not re.fullmatch(r"[a-f0-9]{64}",digest)
                        or type(size) is not int or mime not in {"audio/wav","audio/mpeg","video/mp4","video/webm"}
                        or not review_digest or not re.fullmatch(r"[a-f0-9]{64}",review_digest)
                        or not isinstance(snapshot,dict) or snapshot.get("owner")!=owner
                        or snapshot.get("asset_id")!=asset or snapshot.get("source_sha256")!=digest
                        or hashlib.sha256(json.dumps(snapshot,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()!=review_digest):
                    raise RecoveryError("A private reviewed speech revision has invalid source identity.")
                key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
                if files.get(key)!={"sha256":digest,"size":size}:
                    raise RecoveryError("A private reviewed speech original revision is missing or damaged.")
        for owner,snapshot_owner,asset,digest,size,mime,registered,registered_size,registered_mime in rows["workbook_audio"]:
            if owner!=snapshot_owner or not asset or not digest or type(size) is not int or mime not in {"audio/wav","audio/mpeg"}:
                raise RecoveryError("A pinned workbook audio has no valid source ownership.")
            # A guardian can intentionally delete an upload; the lesson then
            # remains unverified. A still-registered upload must match bytes.
            if registered is None:
                continue
            key=f"family-media/{owner.replace('-', '')}/{asset.replace('-', '')}"
            if registered_size!=size or registered_mime!=mime or files.get(key)!={"sha256":digest,"size":size}:
                raise RecoveryError("A pinned workbook audio revision is missing or damaged.")
        for key, digest, size in rows["objects"]:
            if files.get(f"objects/{key[:2]}/{key}") != {"sha256": digest, "size": size}:
                raise RecoveryError("Referenced immutable knowledge object is missing or damaged.")
        for material, size in rows["materials"]:
            digest = material[6:]
            if files.get(f"materials/{digest[:2]}/{material}") != {"sha256": digest, "size": size}:
                raise RecoveryError("Referenced immutable teaching material is missing or damaged.")
        # A correct digest in another family's directory is not a valid backup.
        # Include unpublished uploads as well as the published lesson snapshots.
        # The table may not exist yet when backing up before migration 021.
        if self.query("SELECT to_regclass('public.family_readers') IS NOT NULL") == "t":
            private_rows = json.loads(self.query("SELECT COALESCE(json_agg(json_build_array(family_id,sha256,size)), '[]'::json) FROM public.family_readers"))
            for owner, digest, size in private_rows:
                key = f"open-readers/private/{owner.replace('-', '')}/{digest}.pdf"
                if files.get(key) != {"sha256": digest, "size": size}:
                    raise RecoveryError("A family-owned reader file is missing or damaged.")
        # Exact path and digest must match the runtime lookup, not arbitrary
        # copies anywhere in the tree. The fixed filename is a legacy fallback
        # only if its bytes match the pinned public reader revision.
        for reader_id, digest, owner, snapshot_owner, snapshot_sha in rows["readers"]:
            if reader_id == "i-like-to-read":
                candidates = (f"open-readers/licensed/{digest}.pdf", "open-readers/i-like-to-read.pdf")
            elif reader_id in {"family-pdf","family-workbook","family-pupil-activity"} and owner and owner == snapshot_owner and digest == snapshot_sha:
                candidates = (f"open-readers/private/{owner.replace('-', '')}/{digest}.pdf",)
            else:
                raise RecoveryError("A pinned reader has no valid source ownership.")
            if not any(files.get(key, {}).get("sha256") == digest for key in candidates):
                raise RecoveryError("A pinned original-reader revision is missing from storage.")
        # Narration is a best-effort cache, so an absent clip is not itself a
        # broken reference. Existing clips are still all copied and hash-checked.


def snapshot(assets: Path, bundle: Path, pg: Postgres, revision: str, *, quiesced: bool) -> dict:
    assets, bundle = checked_path(assets), checked_path(bundle, existing=False)
    separate_paths(assets, bundle)
    if not quiesced or not REVISION.fullmatch(revision):
        raise RecoveryError("Confirm application writes stopped and supply the exact deployed commit SHA.")
    pg.check_source()
    files = inventory(assets)
    pg.check_references(files)
    new_directory(bundle)
    try:
        target = bundle / "assets"
        target.mkdir()
        pg.run("pg_dump", ["--format=custom", "--no-owner", "--no-acl", "-f", str(bundle / DUMP)])
        pg.run("pg_restore", ["--list", str(bundle / DUMP)], connects=False)
        copy_inventory(assets, target, files)
        # Detect modified bytes, creations or deletions while the snapshot ran.
        # It remains the operator's job to keep all app writers stopped.
        if inventory(assets) != files:
            raise RecoveryError("Source assets changed while backing up.")
        pg.check_references(files)
        pg.quiet()
        doc = {"schema": SCHEMA, "created_at": datetime.now(timezone.utc).isoformat(), "revision": revision,
               "roots": list(ROOTS), "dump": fingerprint(bundle / DUMP), "files": files}
        (bundle / MANIFEST).write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return verify(bundle)
    except Exception:
        # Never leave a valid-looking manifest on an incomplete bundle. Keep the
        # new private directory for manual inspection; do not remove user paths.
        (bundle / MANIFEST).unlink(missing_ok=True)
        raise


def restore(bundle: Path, assets: Path, pg: Postgres, *, quiesced: bool) -> dict:
    bundle, assets = checked_path(bundle), checked_path(assets, existing=False)
    separate_paths(bundle, assets)
    if not quiesced:
        raise RecoveryError("Confirm no application writers are running on the restore target.")
    doc = verify(bundle)
    pg.check_target()
    pg.run("pg_restore", ["--list", str(bundle / DUMP)], connects=False)
    new_directory(assets)
    copy_inventory(bundle / "assets", assets, doc["files"])
    pg.check_target()
    # One database transaction; no --clean, no --create, no dropping existing data.
    pg.run("pg_restore", ["--single-transaction", "--exit-on-error", "--no-owner", "--no-acl", str(bundle / DUMP)])
    if pg.query("SELECT to_regclass('public.study_schema_migrations') IS NOT NULL") != "t":
        raise RecoveryError("Restored database does not contain the Study for Baby schema.")
    if inventory(assets) != doc["files"]:
        raise RecoveryError("Restored asset verification failed.")
    pg.check_references(doc["files"])
    return doc


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("backup", "restore", "verify"):
        action = commands.add_parser(command)
        action.add_argument("--bundle", required=True, type=Path)
        if command != "verify":
            action.add_argument("--assets", required=True, type=Path)
            action.add_argument("--pg-bin", required=True, type=Path)
            action.add_argument("--port", required=True, type=int)
            action.add_argument("--database", required=True)
            action.add_argument("--user", required=True)
            action.add_argument("--quiesced", action="store_true", help="Confirm all application writes stopped")
        if command == "backup":
            action.add_argument("--revision", required=True)
    args = parser.parse_args()
    try:
        if args.command == "verify":
            doc = verify(args.bundle)
        else:
            pg = Postgres(args.pg_bin, args.port, args.database, args.user, restore=args.command == "restore")
            doc = snapshot(args.assets, args.bundle, pg, args.revision, quiesced=args.quiesced) if args.command == "backup" else restore(args.bundle, args.assets, pg, quiesced=args.quiesced)
        print(f"{args.command}: verified app revision {doc['revision']}, {len(doc['files'])} asset files.")
        return 0
    except (RecoveryError, OSError) as exc:
        detail = str(exc) if isinstance(exc, RecoveryError) else "Local filesystem operation failed (existing path, permissions or storage)."
        print(f"Recovery stopped: {detail}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Foreground single-host Linux invited-pilot launcher, deliberately loopback only.

Creates a new private data root and its own PostgreSQL cluster; never adopts
an existing database, checks sealed release bytes, and never auto-upgrades.
No ordinary provider environment, public ingress or service registration.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import ssl
import stat
import subprocess
import sys
import tarfile
import time
from urllib.parse import urlsplit

import psycopg
from psycopg import sql
from recovery_bundle import checked_path, ROOTS, verify, RecoveryError

REPO = Path(__file__).resolve().parents[1]
DB = "sfb_pilot"
ADMIN = "sfb_pilot_admin"
APP = "sfb_pilot_app"
FORMAT = 1
STORAGE = dict(zip(("KNOWLEDGE_STORAGE", "FAMILY_MEDIA_STORAGE", "READING_STORAGE",
                    "TTS_STORAGE", "MATERIAL_STORAGE"), ROOTS))
SHA = re.compile(r"[0-9a-f]{64}\Z")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


class PilotError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise PilotError(message)


def private_dir(path):
    path=checked_path(path)
    require(path.stat().st_uid == os.getuid() and not path.stat().st_mode & 0o077,
            "Pilot root must be owned by this non-root account and mode 0700.")
    return path


def private_file(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_uid == os.getuid()
            and not path.stat().st_mode & 0o077, "Expected a private owner-only regular file.")
    return path


def write_private(path, data):
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(data)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_digest(path):
    checked_path(path)
    h=hashlib.sha256()
    for p in sorted(path.rglob("*")):
        require(not p.is_symlink(), "Linked release file refused.")
        if p.is_dir():
            continue
        require(p.is_file() and stat.S_ISREG(p.stat().st_mode), "Unexpected release entry.")
        h.update(json.dumps([p.relative_to(path).as_posix(), p.stat().st_size,digest(p)],
                            separators=(",",":")).encode()+b"\n")
    return h.hexdigest()


def port(value):
    require(type(value) is int and 1024 <= value <= 65535 and value not in {15432},
            "Use dedicated nonprivileged ports, never the existing E PostgreSQL port.")
    return value


def origin_details(origin):
    """Browser-facing origin, not the local TLS listener address."""
    try:
        u=urlsplit(origin)
        require(u.scheme=="https" and u.hostname and re.fullmatch(r"[a-z0-9.-]+",u.hostname)
                and not (u.username or u.password or u.path or u.query or u.fragment),
                "Origin must be a canonical HTTPS origin without a path.")
        external=443 if u.port is None else u.port
        canonical="https://"+u.hostname+(":"+str(external) if external!=443 else "")
        require(1<=external<=65535 and origin==canonical,
                "Use the exact browser HTTPS origin (omit the default :443).")
        return u.hostname,external
    except ValueError as e:
        raise PilotError("Invalid dedicated HTTPS origin.") from e


def listener_port(c):
    # Existing initialized non-default-port pilots have no edge_port field.
    _,external=origin_details(c["origin"])
    return port(c.get("edge_port",external))


def free_port(number):
    with socket.socket() as s:
        # A clean stop can leave TCP TIME_WAIT entries. Match normal server
        # restart semantics while still refusing an active listener.
        s.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        try:
            s.bind(("127.0.0.1",number))
            s.listen(1)
        except OSError as e:
            raise PilotError("Dedicated port already occupied; no existing service was stopped.") from e


def env_base(root):
    # A deliberate allowlist: no inherited PG, proxy, cloud, model, or token credentials.
    return {"PATH": os.pathsep.join([str(Path(sys.executable).parent),"/usr/local/bin","/usr/bin","/bin"]),
            "HOME":str(root), "TMPDIR":str(root/"tmp"),"LANG":"C.UTF-8","PYTHONDONTWRITEBYTECODE":"1"}


def pg_env(root,c):
    env=env_base(root)
    if c["pg_library_path"]:
        env["LD_LIBRARY_PATH"]=os.pathsep.join(c["pg_library_path"])
    return env


def app_env(root,c):
    env=env_base(root)
    env.update(STUDY_PILOT_MODE="1",STUDY_REQUIRE_REVIEW="1",STUDY_PILOT_NAMED_STAFF="1",
        STUDY_SECURE_COOKIE="1",STUDY_PUBLIC_ORIGIN=c["origin"],STUDY_OPEN_LIBRARY_SEARCH="0",
        STUDY_WEB_ROOT=str(root/"release/web"),
        STUDY_DATABASE_URL=f"postgresql://{APP}:{c['app_password']}@127.0.0.1:{c['pg_port']}/{DB}",
        STUDY_EDITOR_KEY=c["editor_key"],STUDY_REVIEWER_KEY=c["reviewer_key"])
    for name,folder in STORAGE.items():
        env["STUDY_"+name]=str(root/"assets"/folder)
    off=c["offline"]
    for mode,setting,key in (("ocr","STUDY_PILOT_PRIVATE_READER_OCR","SFB_PRIVATE_OCR_EDGE_KEY"),
            ("child_asr","STUDY_PILOT_PRIVATE_LOCAL_ASR","SFB_PRIVATE_ASR_EDGE_KEY"),
            ("source_asr","STUDY_PILOT_PRIVATE_SOURCE_ASR","SFB_PRIVATE_SOURCE_ASR_EDGE_KEY")):
        if off.get(mode):
            env[setting]="1"
            env[key]=c["edge_keys"][mode]
    if off.get("ocr"):
        for name in ("EXECUTABLE","MODEL"):
            env["STUDY_LOCAL_OCR_"+name]=off["ocr"][name.lower()]
            env["STUDY_LOCAL_OCR_"+name+"_SHA256"]=off["ocr"][name.lower()+"_sha256"]
    if off.get("child_asr") or off.get("source_asr"):
        env["STUDY_LOCAL_ASR_ENABLED"]="1"
        if off.get("child_asr"):
            env["STUDY_LOCAL_CLASSROOM_ASR"]="1"
        for name in ("EXECUTABLE","MODEL"):
            env["STUDY_LOCAL_ASR_"+name]=off["asr"][name.lower()]
            env["STUDY_LOCAL_ASR_"+name+"_SHA256"]=off["asr"][name.lower()+"_sha256"]
    return env


def edge_env(root,c):
    env=env_base(root)
    env.update(SFB_HTTP_PORT=str(c["http_port"]),XDG_DATA_HOME=str(root/"edge-data"),
               XDG_CONFIG_HOME=str(root/"edge-config"))
    for mode,key in (("ocr","SFB_PRIVATE_OCR_EDGE_KEY"),("child_asr","SFB_PRIVATE_ASR_EDGE_KEY"),
                     ("source_asr","SFB_PRIVATE_SOURCE_ASR_EDGE_KEY")):
        if c["offline"].get(mode):
            env[key]=c["edge_keys"][mode]
    return env


def checked_binary(path):
    p=Path(path).resolve(strict=True)
    require(p.is_file() and os.access(p,os.X_OK), "Missing required native executable.")
    return str(p)


def offline_config(value):
    require(isinstance(value,dict) and set(value)<={"ocr","asr","child_asr","source_asr"},
            "Unknown offline capability configuration.")
    for name in ("child_asr","source_asr"):
        require(type(value.get(name,False)) is bool,"ASR modes require explicit boolean flags.")
    require(bool(value.get("asr")) == bool(value.get("child_asr") or value.get("source_asr")),
            "Provide pinned ASR dependencies exactly when enabling an ASR mode.")
    for name in ("ocr","asr"):
        if name not in value:
            continue
        item=value[name]
        require(isinstance(item,dict) and set(item)=={"executable","model","executable_sha256","model_sha256"},
                "Offline dependency fields must be exact paths and SHA-256 values.")
        for part in ("executable","model"):
            p=Path(item[part])
            require(p.is_absolute() and p.resolve(strict=True)==p and p.is_file() and
                    SHA.fullmatch(item[part+"_sha256"]) and digest(p)==item[part+"_sha256"],
                    "Offline dependency missing, linked or digest mismatch.")
            if part=="executable":
                require(os.access(p,os.X_OK),"Offline executable not runnable.")
        if name=="ocr":
            require(Path(item["model"]).name=="eng.traineddata","Only the pinned English OCR model is supported.")
        else:
            private_dir(Path(item["model"]).parent)
            require(os.access(Path(item["model"]).parent,os.W_OK),"ASR requires a private writable temporary model directory.")
    return value


def verify_config(root,c):
    require(c["format"]==FORMAT and re.fullmatch(r"[0-9a-f]{40}",c["revision"]) and
            SHA.fullmatch(c["release_digest"]) and re.fullmatch(r"[0-9]{10,30}",c["cluster_id"]),
            "Invalid initialized pilot metadata.")
    edge=listener_port(c)
    require(len({port(c["pg_port"]),port(c["http_port"]),edge})==3,"Pilot ports must be distinct.")
    values=[c[k] for k in ("app_password","admin_password","editor_key","reviewer_key")]+list(c["edge_keys"].values())
    require(set(c["edge_keys"])=={"ocr","child_asr","source_asr"} and all(TOKEN.fullmatch(x) for x in values)
            and len(set(values))==len(values), "Pilot credentials must be distinct generated secrets.")
    private_dir(root/"release")
    require(tree_digest(root/"release")==c["release_digest"],"Sealed release bytes changed; do not start.")
    for path in ("postgres","assets","tmp","logs","backups","edge-data","edge-config","tls"):
        private_dir(root/path)
    for folder in ROOTS:
        private_dir(root/"assets"/folder)
    for name,expected in c["tls"].items():
        require(name in {"cert.pem","key.pem","ca.pem"} and SHA.fullmatch(expected),"Invalid TLS metadata.")
        require(digest(private_file(root/"tls"/name))==expected,"TLS file changed; do not start.")
    require({"cert.pem","key.pem"}<=set(c["tls"]),"Missing TLS material.")
    require(checked_binary(c["caddy"])==c["caddy"],"Caddy path changed.")
    require(checked_binary(str(Path(c["pg_bin"])/"postgres"))==str(Path(c["pg_bin"])/"postgres"),
            "PostgreSQL path changed.")
    offline_config(c["offline"])
    require(all(shutil.which(b,path=env_base(root)["PATH"]) for b in ("ffmpeg","ffprobe")),"FFmpeg and FFprobe are required.")
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(root/"tls/cert.pem",root/"tls/key.pem")


def load(root):
    root=private_dir(root)
    p=private_file(root/"pilot.json")
    require(p.stat().st_size<=40000,"Invalid pilot metadata.")
    c=json.loads(p.read_text(encoding="utf-8"))
    verify_config(root,c)
    return root,c


@contextmanager
def lock(root):
    path=root/"run.lock"
    fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as e:raise PilotError("Pilot already running or maintenance active.") from e
        yield
    finally:
        os.close(fd)


def logged(root,label,args,env,cwd=None):
    path=root/"logs"/(label+".log")
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW,0o600),"ab") as log:
        return subprocess.Popen(args,env=env,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                                start_new_session=True)


def run_checked(root,label,args,env,cwd=None,timeout=180):
    p=logged(root,label,args,env,cwd)
    try:
        require(p.wait(timeout=timeout)==0,label+" failed; inspect private runtime log.")
    except BaseException:
        stop(p)
        raise


def stop(p,postgres=False):
    if p is None or p.poll() is not None:
        return
    try:
        if postgres:
            p.send_signal(signal.SIGINT)  # fast, clean shutdown of this child cluster only
        else:
            os.killpg(p.pid,signal.SIGTERM)
    except ProcessLookupError:return
    try:p.wait(timeout=20)
    except subprocess.TimeoutExpired:
        try:os.killpg(p.pid,signal.SIGKILL)
        except ProcessLookupError:pass
        p.wait(timeout=10)


def admin_connection(root,c,dbname="postgres"):
    return psycopg.connect(host="127.0.0.1",port=c["pg_port"],dbname=dbname,user=ADMIN,
                           password=c["admin_password"],connect_timeout=2,autocommit=True)


def app_connection(c):
    return psycopg.connect(host="127.0.0.1",port=c["pg_port"],dbname=DB,user=APP,
           password=c["app_password"],connect_timeout=2,autocommit=True)


def identity(root,c,conn,expected=True):
    directory,ident=conn.execute("SELECT current_setting('data_directory'),system_identifier::text FROM pg_control_system()").fetchone()
    require(Path(directory).resolve()==root/"postgres" and
            (not expected or ident==c["cluster_id"]),"PostgreSQL is not this pilot's dedicated cluster.")
    return ident


@contextmanager
def postgres(root,c,initializing=False):
    free_port(c["pg_port"])
    require(not (root/"postgres/postmaster.pid").exists(),
            "Existing PostgreSQL pid file; investigate this pilot locally, no process was stopped.")
    p=logged(root,"postgres",[str(Path(c["pg_bin"])/"postgres"),"-D",str(root/"postgres"),
        "-h","127.0.0.1","-p",str(c["pg_port"]),
        "-c","unix_socket_directories=","-c","log_statement=none","-c","log_min_error_statement=panic"],
        pg_env(root,c))
    try:
        deadline=time.monotonic()+30
        while time.monotonic()<deadline:
            require(p.poll() is None,"Dedicated PostgreSQL exited during startup.")
            try:
                with admin_connection(root,c) as conn:
                    ident=identity(root,c,conn,not initializing)
                break
            except psycopg.OperationalError:time.sleep(.2)
        else:raise PilotError("Dedicated PostgreSQL did not become ready.")
        yield ident,p
    finally:stop(p,postgres=True)


def check_live_db(root,c):
    with admin_connection(root,c) as conn:
        identity(root,c,conn)
    with app_connection(c) as conn:
        db,user,superuser=conn.execute("SELECT current_database(),current_user,rolsuper FROM pg_roles WHERE rolname=current_user").fetchone()
        require(db==DB and user==APP and not superuser,"App must use only the dedicated non-superuser database role.")
        actual=[r[0] for r in conn.execute("SELECT filename FROM public.study_schema_migrations ORDER BY filename")]
    expected=sorted(p.name for p in (root/"release/backend/migrations").glob("[0-9]*.sql"))
    require(expected==actual and bool(expected),"Schema ledger mismatch. Stop and rehearse backup/restore; no automatic upgrade.")
    return actual[-1]


def git_env():
    return {"PATH":"/usr/local/bin:/usr/bin:/bin","LANG":"C.UTF-8","GIT_CONFIG_NOSYSTEM":"1","GIT_CONFIG_GLOBAL":"/dev/null"}


def command_output(args,cwd=None):
    result=subprocess.run(args,cwd=cwd,env=git_env(),stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,check=True,timeout=30)
    return result.stdout


def init(args):
    root=checked_path(args.root,existing=False)
    checked_path(root.parent)
    require(not root.exists(),"Initialize a new private root; existing paths are never adopted.")
    require(root!=REPO and REPO not in root.parents and root not in REPO.parents,
            "Pilot runtime and source checkout must be separate trees.")
    _,external=origin_details(args.origin)
    edge=port(args.edge_port if args.edge_port is not None else (8443 if external==443 else external))
    require(len({port(args.pg_port),port(args.http_port),edge})==3,"Pilot ports must be distinct.")
    for p in (args.pg_port,args.http_port,edge):free_port(p)
    require(re.fullmatch(r"[0-9a-f]{40}",args.revision) and
            command_output(["git","rev-parse","HEAD"],REPO).decode().strip()==args.revision,
            "Checkout must be the explicitly chosen exact revision.")
    require(subprocess.run(["git","diff","--quiet","HEAD","--"],cwd=REPO,env=git_env()).returncode==0,
            "Committed release files have uncommitted changes.")
    untracked=command_output(["git","ls-files","--others","--exclude-standard"],REPO).decode().splitlines()
    require(not set(untracked)-{"frontend/node_modules"},"Untracked source files in release checkout.")
    pg_bin=Path(args.pg_bin).resolve(strict=True)
    for b in ("postgres","initdb","psql","pg_dump","pg_restore"):checked_binary(str(pg_bin/b))
    caddy=checked_binary(args.caddy)
    npm=checked_binary(shutil.which("npm") or "")
    node=checked_binary(shutil.which("node") or "")
    private_file(Path(args.key))
    libs=[str(Path(p).resolve(strict=True)) for p in args.pg_library_path]
    require(all(Path(p).is_dir() for p in libs),"Invalid native PostgreSQL library path.")
    off={}
    if args.offline_config:
        config_path=private_file(Path(args.offline_config))
        require(config_path.stat().st_size<=40000,"Offline configuration exceeds its size limit.")
        off=offline_config(json.loads(config_path.read_text()))
    root.mkdir(mode=0o700)
    for folder in ("assets","tmp","logs","backups","edge-data","edge-config","tls","release"):
        (root/folder).mkdir(mode=0o700)
    for folder in ROOTS:(root/"assets"/folder).mkdir(mode=0o700)
    tls={}
    for label,p in (("cert.pem",args.cert),("key.pem",args.key),("ca.pem",args.ca)):
        if p:
            source=Path(p)
            require(source.is_file() and not source.is_symlink(),"Expected regular TLS source file.")
            target=root/"tls"/label
            with target.open("xb") as out:out.write(source.read_bytes())
            target.chmod(0o600);tls[label]=digest(target)
    ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(root/"tls/cert.pem",root/"tls/key.pem")
    # Explicitly build the clean revision, using dependencies prepared by operator.
    # The pinned vision assets must be present or the build fails.
    build_env={**env_base(root),"STUDY_REQUIRE_VISION":"1"}
    build_env["PATH"]=str(Path(node).parent)+os.pathsep+str(Path(shutil.which("npm")).parent)+os.pathsep+build_env["PATH"]
    run_checked(root,"frontend-build",[npm,"run","build"],build_env,REPO/"frontend",300)
    require(subprocess.run(["git","diff","--quiet","HEAD","--"],cwd=REPO,env=git_env()).returncode==0,
            "Build changed tracked source; refuse to seal.")
    archive=command_output(["git","archive",args.revision,"backend","deploy/Caddyfile.pilot-routes","scripts/recovery_bundle.py"],REPO)
    with tarfile.open(fileobj=io.BytesIO(archive),mode="r:") as tar:
        tar.extractall(root/"release",filter="data")
    tree_digest(REPO/"frontend/dist")
    shutil.copytree(REPO/"frontend/dist",root/"release/web")
    require((root/"release/web/index.html").is_file(),"Frontend build did not produce index.html.")
    c={"format":FORMAT,"revision":args.revision,"release_digest":tree_digest(root/"release"),
       "origin":args.origin,"edge_port":edge,"pg_port":args.pg_port,"http_port":args.http_port,"pg_bin":str(pg_bin),
       "pg_library_path":libs,"caddy":caddy,"tls":tls,"offline":off,
       **{k:secrets.token_urlsafe(32) for k in ("app_password","admin_password","editor_key","reviewer_key")},
       "edge_keys":{k:secrets.token_urlsafe(32) for k in ("ocr","child_asr","source_asr")}}
    pw=root/"tmp/initdb-password"
    write_private(pw,c["admin_password"]+"\n")
    try:
        run_checked(root,"initdb",[str(pg_bin/"initdb"),"-D",str(root/"postgres"),"-U",ADMIN,
            "--auth=scram-sha-256","--pwfile="+str(pw),"--encoding=UTF8","--no-locale"],pg_env(root,c))
    finally:pw.unlink(missing_ok=True)
    with lock(root),postgres(root,c,initializing=True) as (ident,_):
        c["cluster_id"]=ident
        with admin_connection(root,c) as conn:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {}").format(
                sql.Identifier(APP),sql.Literal(c["app_password"])))
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(DB),sql.Identifier(APP)))
        run_checked(root,"migration",[sys.executable,"migrate.py"],app_env(root,c),root/"release/backend")
        ledger=check_live_db(root,c)
        # Seal only after confirmed initialized cluster and complete migrations.
        verify_config(root,c)
        write_private(root/"pilot.json",json.dumps(c,indent=2)+"\n")
    print(f"Initialized new independent pilot at revision {c['revision']}; migration {ledger}. HTTPS not running.",flush=True)


def health(root,c):
    host,_=origin_details(c["origin"])
    edge=listener_port(c)
    authority=urlsplit(c["origin"]).netloc
    context=ssl.create_default_context(cafile=str(root/"tls/ca.pem") if "ca.pem" in c["tls"] else None)
    with socket.create_connection(("127.0.0.1",edge),timeout=2) as raw:
        with context.wrap_socket(raw,server_hostname=host) as sock:
            sock.sendall(f"GET /api/health HTTP/1.1\r\nHost: {authority}\r\nConnection: close\r\n\r\n".encode("ascii"))
            response=http.client.HTTPResponse(sock);response.begin()
            require(response.status==200 and response.getheader("Cache-Control")=="no-store"
                    and json.loads(response.read(2048))=={"status":"ok"},"TLS application health failed.")


def caddyfile(root,c):
    # A new per-run file in the owned root. Never modify machine-level Caddy.
    def quote(p):return json.dumps(str(p))
    host,_=origin_details(c["origin"])
    site=f"https://{host}:{listener_port(c)}"
    return ("{\n admin off\n auto_https off\n}\n"+site+" {\n bind 127.0.0.1\n tls "+
            quote(root/"tls/cert.pem")+" "+quote(root/"tls/key.pem")+"\n import "+
            quote(root/"release/deploy/Caddyfile.pilot-routes")+"\n}\n")


def serve(root,c):
    edge=listener_port(c)
    with lock(root):
        free_port(c["http_port"]);free_port(edge)
        cfg=root/"tmp"/("Caddyfile-"+secrets.token_hex(8))
        write_private(cfg,caddyfile(root,c))
        api=proxy=None
        interrupted=False
        def halt(_sig,_frame):
            nonlocal interrupted
            interrupted=True
        previous={s:signal.signal(s,halt) for s in (signal.SIGINT,signal.SIGTERM)}
        try:
            run_checked(root,"caddy-validate",[c["caddy"],"validate","--config",str(cfg),"--adapter","caddyfile"],edge_env(root,c))
            with postgres(root,c) as (_,database_process):
                try:
                    ledger=check_live_db(root,c)
                    api=logged(root,"api",[sys.executable,"-m","uvicorn","main:app","--host","127.0.0.1","--port",
                        str(c["http_port"]),"--forwarded-allow-ips","127.0.0.1","--no-access-log"],app_env(root,c),root/"release/backend")
                    proxy=logged(root,"edge",[c["caddy"],"run","--config",str(cfg),"--adapter","caddyfile"],edge_env(root,c))
                    deadline=time.monotonic()+60
                    while not interrupted and time.monotonic()<deadline:
                        require(database_process.poll() is None and api.poll() is None and proxy.poll() is None,"Pilot process exited; see private logs.")
                        try:health(root,c);break
                        except (OSError,PilotError):time.sleep(.25)
                    else:raise PilotError("Verified HTTPS health did not become ready.")
                    print(f"READY origin {c['origin']}; loopback TLS 127.0.0.1:{edge} (not public); revision {c['revision']}, ledger {ledger}",flush=True)
                    while not interrupted:
                        require(database_process.poll() is None and api.poll() is None and proxy.poll() is None,"Pilot process exited; stop both services.")
                        time.sleep(.3)
                finally:
                    stop(proxy);stop(api)
        finally:
            cfg.unlink(missing_ok=True)
            for s,handler in previous.items():signal.signal(s,handler)


def backup(root,c,name):
    require(re.fullmatch(r"[A-Za-z0-9_-]{1,60}",name),"Use a new simple backup name.")
    bundle=root/"backups"/name
    require(not bundle.exists(),"Backup already exists.")
    with lock(root),postgres(root,c):
        check_live_db(root,c)
        args=[sys.executable,str(root/"release/scripts/recovery_bundle.py"),"backup","--bundle",str(bundle),
              "--assets",str(root/"assets"),"--pg-bin",c["pg_bin"],"--port",str(c["pg_port"]),"--database",DB,
              "--user",APP,"--quiesced","--revision",c["revision"]]
        run_checked(root,"backup",args,{**pg_env(root,c),"PGPASSWORD":c["app_password"]},timeout=600)
        doc=verify(bundle)
    print(f"Verified private backup: {name}; {len(doc['files'])} assets, revision {doc['revision']}.",flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    create=sub.add_parser("init")
    for name in ("root","revision","origin","pg-bin","caddy","cert","key"):
        create.add_argument("--"+name,required=True)
    create.add_argument("--pg-port",type=int,required=True);create.add_argument("--http-port",type=int,required=True)
    create.add_argument("--edge-port",type=int,help="Separate nonprivileged loopback TLS port (default 8443 for standard HTTPS)")
    create.add_argument("--ca");create.add_argument("--pg-library-path",action="append",default=[])
    create.add_argument("--offline-config")
    create.add_argument("--confirm-new-independent-pilot",action="store_true",required=True)
    for cmd in ("check","serve","status","backup","staff"):
        item=sub.add_parser(cmd)
        item.add_argument("--root",required=True)
        if cmd=="backup":item.add_argument("--name",required=True)
        if cmd=="staff":
            item.add_argument("args",nargs=argparse.REMAINDER)
    args=parser.parse_args()
    try:
        require(sys.platform.startswith("linux") and os.getuid()!=0,"Use a dedicated non-root Linux account.")
        os.umask(0o077)
        # psycopg itself also executes in this process. Refuse implicit libpq
        # redirection to a service file, hostaddr, or inherited options.
        for name in list(os.environ):
            if name.upper().startswith("PG"):del os.environ[name]
        def interrupt(_sig,_frame):raise PilotError("Interrupted; stopping owned processes.")
        signal.signal(signal.SIGTERM,interrupt)
        signal.signal(signal.SIGINT,interrupt)
        if args.command=="init":init(args);return 0
        root,c=load(args.root)
        if args.command=="check":
            print(f"Sealed revision {c['revision']} verified offline. No database or service started.")
        elif args.command=="serve":serve(root,c)
        elif args.command=="status":
            ledger=check_live_db(root,c);health(root,c)
            print(f"HTTPS healthy (loopback only); revision {c['revision']}; migration {ledger}.")
        elif args.command=="backup":backup(root,c,args.name)
        else:
            check_live_db(root,c)
            # This operator command returns a newly issued individual credential
            # once via the operator's private terminal, never via process logs.
            require(args.args and args.args[0] in {"issue","list","revoke"},"Choose staff issue/list/revoke.")
            result=subprocess.run([sys.executable,"manage_staff.py","--confirm-independent-pilot",*args.args],
                                  cwd=root/"release/backend",env=app_env(root,c),check=False)
            return result.returncode
        return 0
    except (PilotError,RecoveryError,OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError,psycopg.Error) as e:
        # Never echo DSNs, environment, TLS private material, user payloads or credentials.
        print("Pilot stopped: "+(str(e) if isinstance(e,PilotError) else
              "configuration, native dependency, database, or filesystem check failed; inspect local private logs."),file=sys.stderr)
        return 1


if __name__=="__main__":
    raise SystemExit(main())

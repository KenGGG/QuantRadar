"""Start only the V2 local service. A occupied port fails without killing it."""
import os,socket,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"backend"))
if __name__=="__main__":
    if (ROOT / ".git").is_file() and "QUANTRADAR2_BULLETTRADE_SOURCE" not in os.environ:
        import subprocess
        common = subprocess.check_output(
            ["git", "-C", str(ROOT), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            text=True,
        )
        project = Path(common.strip()).parent
        os.environ["QUANTRADAR2_BULLETTRADE_SOURCE"] = str(project.parents[1] / "BulletTrade")
    host=os.environ.get("QUANTRADAR2_HOST","0.0.0.0")
    port=int(os.environ.get("QUANTRADAR2_PORT","7242"))
    sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
    try:sock.bind((host,port));sock.listen(16)
    except OSError as error:raise SystemExit(f"V2 port {port} is unavailable: {error}")
    os.environ["LOG_DIR"]=str(Path(os.environ.get("QUANTRADAR2_RUNTIME",str(ROOT/"var/quantradar2")))/"logs"/"api")
    from quantradar2.api import create_app
    from quantradar2.runtime import Runtime
    import uvicorn
    runtime=Runtime.from_env();runtime.root.mkdir(parents=True,exist_ok=True)
    import psutil,json
    (runtime.root/"api-process.json").write_text(json.dumps({"pid":os.getpid(),"process_created":psutil.Process().create_time(),"port":port,"host":host}),encoding="utf-8")
    uvicorn.Server(uvicorn.Config(create_app(runtime),host=host,port=port,log_level="info",proxy_headers=False)).run(sockets=[sock])

"""Export a verified weekly sample and restore it to a new, isolated runtime."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile

from .frozen import canonical
from .projects import PROTOCOL, WEEKLY, daily_files, digest, snapshot_dir, weekly_repo
from .qmt_files import executable
from .runtime import ROOT, Runtime


def input_names():
    return [p.as_posix() for p in daily_files()] + ["corporate-actions.json", "manifest.json"]


def implementation():
    return {name: digest(ROOT / "scripts" / name) for name in ["v2_logbias_rotation.py","v2_riskparity_momentum.py"]}


def export(runtime, run, destination):
    if not re.fullmatch("[0-9a-f]{32}", run):
        raise ValueError("运行 ID 无效")
    results = runtime.root / "project-runs" / run
    verified = json.loads((results / "verification.json").read_bytes())
    inputs = snapshot_dir(runtime)
    if verified["snapshot_sha256"] != digest(inputs / "manifest.json"):
        raise ValueError("该次运行的输入快照不匹配")
    manifest = json.loads((inputs / "manifest.json").read_bytes())
    if manifest != {n:digest(inputs/n) for n in input_names() if n != "manifest.json"}:
        raise ValueError("输入快照损坏")
    if verified["source_revision"] != PROTOCOL["revision"] or verified["script_sha256"] != implementation()["v2_logbias_rotation.py"]:
        raise ValueError("复现脚本或策略版本与该次运行不匹配")
    repo = weekly_repo(runtime)
    if subprocess.check_output(["git","-C",str(repo),"rev-parse","HEAD"],text=True).strip() != PROTOCOL["revision"]:
        raise ValueError("上游代码版本不匹配")
    destination = Path(destination)
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp)
        bundle = stage/"upstream.bundle"
        subprocess.run(["git","-C",str(repo),"bundle","create",str(bundle.resolve()),"HEAD"],check=True)
        files = {"inputs/"+n:inputs/n for n in input_names()}
        for name in PROTOCOL["reference_hashes"]:
            if digest(results/name) != verified["hashes"][name]:
                raise ValueError("运行证据校验失败：" + name)
            files["results/"+name] = results/name
        files.update({"results/verification.json":results/"verification.json","upstream.bundle":bundle})
        record = dict(version=1, project=WEEKLY, run=run, revision=PROTOCOL["revision"],
                      reader=digest(executable()), scripts=implementation(), files={k:digest(v) for k,v in files.items()})
        archive = stage/"verified.zip"
        with zipfile.ZipFile(archive,"w",compression=zipfile.ZIP_DEFLATED) as z:
            for name,path in files.items():
                z.write(path,name)
            z.writestr("bundle.json",canonical(record))
        with zipfile.ZipFile(archive) as z:
            if any(hashlib.sha256(z.read(n)).hexdigest()!=h for n,h in record["files"].items()):
                raise ValueError("导出期间证据发生变化")
        os.replace(archive,destination)
    return digest(destination)


def restore(archive, target, expected_hash):
    target = Path(target).resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError("恢复目录必须为空")
    if not re.fullmatch("[0-9a-fA-F]{64}",expected_hash) or digest(Path(archive)) != expected_hash.lower():
        raise ValueError("证据包 SHA-256 校验失败")
    allowed = {"inputs/"+n for n in input_names()} | {"results/"+n for n in PROTOCOL["reference_hashes"]}
    allowed.update({"results/verification.json","upstream.bundle","bundle.json"})
    target.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp, zipfile.ZipFile(archive) as z:
        staging = Path(temp)/"runtime"
        runtime = Runtime(staging, staging/"absent.env")
        entries = z.infolist()
        if (set(z.namelist()) != allowed or len(entries)!=len(allowed)
                or sum(i.file_size for i in entries)>512*1024*1024
                or any(stat.S_ISLNK(i.external_attr >> 16) for i in entries)):
            raise ValueError("证据包文件清单不符合周度项目协议")
        record = json.loads(z.read("bundle.json"))
        if (record["version"]!=1 or record["project"]!=WEEKLY or record["revision"]!=PROTOCOL["revision"]
                or record["scripts"]!=implementation() or record["reader"]!=digest(executable())
                or set(record["files"])!=allowed-{"bundle.json"}):
            raise ValueError("运行环境或协议身份不匹配")
        for name,expected in record["files"].items():
            data = z.read(name)
            if hashlib.sha256(data).hexdigest()!=expected:
                raise ValueError("归档成员校验失败：" + name)
            if name.startswith("inputs/"):
                path = snapshot_dir(runtime)/name[7:]
            else:
                path = staging/"restored-evidence"/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        repo = staging/"project-sources"/WEEKLY
        git_bundle = staging/"restored-evidence/upstream.bundle"
        subprocess.run(["git","clone","--quiet","--no-checkout",str(git_bundle),str(repo)],check=True)
        subprocess.run(["git","-C",str(repo),"checkout","--quiet","--detach",PROTOCOL["revision"]],check=True)
        if target.is_dir():
            target.rmdir()
        staging.rename(target)
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action",required=True)
    save = sub.add_parser("export")
    save.add_argument("run")
    save.add_argument("archive",type=Path)
    load = sub.add_parser("restore")
    load.add_argument("archive",type=Path)
    load.add_argument("target",type=Path)
    load.add_argument("--sha256",required=True)
    args = parser.parse_args()
    if args.action=="export":
        print(export(Runtime.from_env(),args.run,args.archive))
    else:
        print(restore(args.archive,args.target,args.sha256)["project"])

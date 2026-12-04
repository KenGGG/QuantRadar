"""Build immutable ZIP responses without buffering the archive in application memory."""
import hashlib
import json
from functools import lru_cache
import tempfile
import zipfile
from pathlib import Path


@lru_cache(maxsize=1024)
def source_digest(path, stamp):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def cached_zip(directory, entries):
    directory.mkdir(parents=True, exist_ok=True)
    entries = sorted(entries, key=lambda entry: entry[1])
    def signature():
        metadata = []
        for path, name in entries:
            stat = path.stat()
            stamp = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            metadata.append((name, source_digest(path, stamp)))
        return hashlib.sha256(json.dumps(metadata).encode()).hexdigest()

    for _ in range(3):
        key = signature()
        destination = directory / (key + ".zip")
        if destination.is_file():
            return destination
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            pending = Path(temp.name)
        try:
            with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as archive:
                for path, name in entries:
                    archive.write(path, name)
            if signature() == key:
                if not destination.exists():
                    pending.replace(destination)
                return destination
        finally:
            pending.unlink(missing_ok=True)
    raise ValueError("Evidence changed during ZIP export. Retry after publication.")


def prepared_download(run_dir, manifest_digest):
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask
    manifest = (run_dir/"prepared_archive.json").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != manifest_digest:
        raise ValueError("Prepared archive manifest checksum mismatch")
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as temp:
        pending = Path(temp.name)
    try:
        with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, expected in json.loads(manifest).items():
                path = run_dir/name
                if path.resolve() != path or not path.is_relative_to(run_dir/"prepared"):
                    raise ValueError("Invalid prepared archive member")
                digest = hashlib.sha256()
                with path.open("rb") as source, archive.open(name, "w", force_zip64=True) as member:
                    while block := source.read(1024*1024):
                        digest.update(block)
                        member.write(block)
                if digest.hexdigest() != expected:
                    raise ValueError("Prepared archive member checksum mismatch")
        return FileResponse(pending, filename="frozen_data.zip", media_type="application/zip",
                            background=BackgroundTask(pending.unlink, missing_ok=True))
    except BaseException:
        pending.unlink(missing_ok=True)
        raise

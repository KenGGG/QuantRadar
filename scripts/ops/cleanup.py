"""Inventory old workspace test directories. Use --apply to remove those listed."""
import argparse
import json
import re
import stat
import shutil
import time
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    root = (Path(__file__).resolve().parents[2] / "var").resolve(strict=True)
    cutoff = time.time() - 7 * 86400
    for path in sorted(root.iterdir()):
        legacy_test = re.fullmatch(r"hj-[a-z0-9-]+-(?:tests(?:-auto)?|pytest-cache)|hmm-[a-z0-9-]+-test-[0-9]+", path.name)
        if not (path.name.startswith(("pytest-", "test-")) or legacy_test) or not path.is_dir():
            continue
        if path.is_symlink() or path.is_junction() or path.resolve().parent != root:
            continue
        if any(p.lstat().st_mtime >= cutoff or p.is_symlink() or p.is_junction()
               for p in (path, *path.rglob("*"))):
            continue
        print(path)
        if args.apply:
            shutil.rmtree(path)

    cache = root / "quantradar2" / "data-cache"
    if not cache.is_dir() or cache.resolve() != cache:
        return
    for marker in cache.glob("*/dataset-manifest.json"):
        if marker.resolve() != marker or not re.fullmatch("[0-9a-f]{64}", marker.parent.name):
            continue
        meta = json.loads(marker.read_bytes())
        if meta.get("version") != 2:
            continue
        for obj in marker.parent.iterdir():
            if not re.fullmatch("[0-9a-f]{64}", obj.name) or obj.resolve() != obj:
                continue
            info = obj.stat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mtime >= cutoff
                    or obj.name == meta["sha256"]):
                continue
            print(obj)
            if args.apply and obj.name != json.loads(marker.read_bytes())["sha256"] and obj.stat().st_nlink == 1:
                obj.chmod(stat.S_IWRITE | stat.S_IREAD)
                obj.unlink()


if __name__ == "__main__":
    main()

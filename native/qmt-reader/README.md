# qmt-parser bridge

Small stdin/stdout JSON executable used by `.venv-v2`. It calls the actual
[sunnysab/qmt-parser](https://github.com/sunnysab/qmt-parser) Rust library,
revision `0862d09de5bcf6fc489b5d1db75d774139cff06e`, without Polars.
Dependency source is GPL-3.0-only; see its LICENSE. This bridge is GPL-3.0-only.

No SDK, service, update or trading calls. Daily and minute output preserves the
file's raw previous close; no automatic adjustment or suspension inference.
Finance output preserves column order, duplicate names and unknown columns.
Parsing alone does not qualify historical financial publication semantics.

Some BigQMT daily files have a leading 64-byte metadata record with the exact
record id `0x7ffffffffffffffe`. The bridge removes only that record before
calling the pinned DailyReader. It never discards arbitrary bad quotes. This
layout was checked against QMT native history for 002605; source files are not
rewritten by the reader.

Build: `.venv-v2/Scripts/python.exe scripts/v2_build_qmt_reader.py`.
The builder uses cargo already on PATH, or the isolated toolchain under
`var/toolchain`. It installs only `var/bin/qmt-reader.exe`.

Input: `{"operation":"daily|minute|finance","path":"absolute DAT path"}`.
Output: one JSON object. Errors exit 2. `--version` reports dependency revision.
LevelDB operations are deliberately not exposed because opening a live QMT
database may acquire locks and write files. They require a separate read-only
or isolated working-copy design before use.

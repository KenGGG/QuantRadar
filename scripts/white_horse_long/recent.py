"""End-of-year sensitivity with the last available index constituent file."""

from quantradar2.dynamic_prepared import prepare, verify

from . import BASE, job, read, save


def snapshot():
    dst = job("recent")
    request = read(BASE / "main.json")["config"].copy()
    request.update(end_date="2026-12-28", reference_date="2026-12-28", refresh_data=True)
    plan = read(job("main") / "request.json")["data_requirements"]
    save(dst / "request.json", request)
    meta = prepare(
        request, plan, dst / "prepared", BASE.parents[1] / "data-cache", {"kind": "year_end_comparison"}
    )
    verify(dst / "prepared")
    save(dst / "data_preparation.json", meta)
    print(meta)


if __name__ == "__main__":
    snapshot()

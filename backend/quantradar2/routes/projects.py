import json
import re

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..projects import ARTIFACTS, MARKET, PROTOCOL, WEEKLY, Projects, checks
from ..runtime import ROOT


class ProjectInput(BaseModel):
    title: str = Field(min_length=1, max_length=240)
    source: str = Field(min_length=1, max_length=2000)
    question: str = Field(min_length=1, max_length=4000)


def build_router(store, runtime, research):
    projects = Projects(store, runtime, research)
    router = APIRouter(prefix="/api/v2")

    @router.get("/projects")
    def catalog():
        return projects.catalog()

    @router.post("/projects", status_code=201)
    def create(body: ProjectInput):
        return projects.create(**body.model_dump())

    @router.get("/project-runs")
    def runs():
        return projects.runs()

    @router.get("/projects/{identity}")
    def detail(identity: str):
        project = next((p for p in projects.catalog() if p["id"] == identity), None)
        if not project:
            raise HTTPException(404, "未知项目")
        history = projects.runs(identity)
        with store.connection() as db:
            study_ids = [r[0] for r in db.execute("SELECT study FROM reproduction_study_links WHERE project=?", (identity,))]
        if project["kind"] == "study":
            study_ids.append(identity)
        studies = []
        for study_id in study_ids:
            study = research.study(study_id)
            studies.append(dict(id=study_id, title=study["title"], revision=study["revision_id"],
                                runs=[e["run_id"] for e in study["experiments"] if e["run_id"]]))
        for run in history:
            if run["status"] == "completed":
                path = runtime.root / "project-runs" / run["id"] / "verification.json"
                if path.is_file():
                    run["verification"] = json.loads(path.read_text("utf-8"))
        return project | dict(checks=checks(runtime, identity), runs=history, studies=studies,
                              protocol=PROTOCOL if identity == WEEKLY else None)

    @router.put("/projects/{identity}/studies/{study_id}")
    def link(identity: str, study_id: str):
        if not any(p["id"] == identity and p["kind"] != "study" for p in projects.catalog()):
            raise HTTPException(404, "未知复现项目")
        research.study(study_id)
        with store.connection() as db:
            db.execute("INSERT OR IGNORE INTO reproduction_study_links VALUES (?,?)", (identity, study_id))
        return {"id": study_id}

    @router.post("/projects/{identity}/runs", status_code=202)
    def submit(identity: str):
        return projects.submit(identity)

    @router.get("/projects/full-market-etf/evidence")
    def market_evidence():
        return FileResponse(ROOT / "docs/research" / MARKET / "REPORT.md", filename="full-market-etf.md")

    @router.get("/project-runs/{identity}/files/{name}")
    def artifact(identity: str, name: str):
        if not re.fullmatch("[0-9a-f]{32}", identity) or name not in ARTIFACTS:
            raise HTTPException(404)
        with store.connection() as db:
            row = db.execute("SELECT status FROM reproduction_runs WHERE id=?", (identity,)).fetchone()
        path = runtime.root / "project-runs" / identity / name
        if not row or row["status"] != "completed" or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, filename=name)

    return router

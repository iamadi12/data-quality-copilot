import logging
import os
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import pipeline
from .ask import CannotAnswer, answer
from .ingest import BadFile, load_csv
from .llm import LLM
from .rules import Rule, dry_run
from .store import Store
from .suggest import suggest

logging.basicConfig(level=logging.INFO)
MAX_BYTES = 10 * 1024 * 1024
SAMPLE = Path(__file__).parent.parent / "evals" / "orders.csv"


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=300)


def create_app(store: Store | None = None, llm: LLM | None = None) -> FastAPI:
    app = FastAPI(title="Data Quality Copilot")
    app.state.store = store or Store()
    app.state.llm = llm or LLM()

    def get_store(request: Request) -> Store:
        return request.app.state.store

    def get_dataset(dataset_id: str, db: Store = Depends(get_store)) -> dict:
        found = db.dataset(dataset_id)
        if not found:
            raise HTTPException(404, "This dataset does not exist.")
        return found

    def view(db: Store, dataset_id: str) -> dict:
        d = db.dataset(dataset_id)
        return {k: d[k] for k in ("id", "name", "profile", "rules")} | {
            "run": pipeline.last_run(db, dataset_id)
        }

    @app.get("/api/health")
    def health():
        return {"ok": True, "model": app.state.llm.model if app.state.llm.ready else None}

    @app.post("/api/datasets")
    def upload(file: UploadFile, db: Store = Depends(get_store)):
        content = file.file.read(MAX_BYTES + 1)
        if len(content) > MAX_BYTES:
            raise HTTPException(413, "The file is over the 10 MB limit.")
        try:
            return view(db, load_csv(db, file.filename or "upload.csv", content))
        except BadFile as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/datasets/sample")
    def sample(db: Store = Depends(get_store)):
        return view(db, load_csv(db, "orders.csv", SAMPLE.read_bytes()))

    @app.get("/api/datasets/{dataset_id}")
    def read(dataset: dict = Depends(get_dataset), db: Store = Depends(get_store)):
        return view(db, dataset["id"])

    @app.post("/api/datasets/{dataset_id}/suggest")
    def suggest_rules(dataset: dict = Depends(get_dataset), db: Store = Depends(get_store)):
        rules, note = suggest(db, app.state.llm, dataset["id"], dataset["profile"])
        db.save_rules(dataset["id"], [r.model_dump() for r in rules])
        return {"rules": rules, "note": note}

    @app.put("/api/datasets/{dataset_id}/rules")
    def save_rules(rules: list[Rule], dataset: dict = Depends(get_dataset), db: Store = Depends(get_store)):
        if len({r.key for r in rules}) != len(rules):
            raise HTTPException(422, "Each column can have only one rule of each kind.")
        try:
            checked = [dry_run(db, dataset["id"], dataset["profile"], r) for r in rules]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        db.save_rules(dataset["id"], [r.model_dump() for r in checked])
        return {"rules": checked}

    @app.post("/api/datasets/{dataset_id}/runs")
    def start_run(dataset: dict = Depends(get_dataset), db: Store = Depends(get_store)):
        approved = [Rule(**r) for r in dataset["rules"] if r["status"] == "approved"]
        if not approved:
            raise HTTPException(409, "Approve at least one rule first.")
        return pipeline.run(db, dataset["id"], dataset["profile"], approved)

    @app.get("/api/datasets/{dataset_id}/held")
    def held(rule: str | None = None, dataset: dict = Depends(get_dataset), db: Store = Depends(get_store)):
        if not pipeline.last_run(db, dataset["id"]):
            raise HTTPException(409, "Run the checks first.")
        where, params = ("WHERE list_contains(_failed, ?)", [rule]) if rule else ("", [])
        return db.rows(f"SELECT * FROM held_{dataset['id']} {where} ORDER BY _row LIMIT 50", params)

    @app.post("/api/datasets/{dataset_id}/ask")
    def ask(body: Question, dataset: dict = Depends(get_dataset), db: Store = Depends(get_store)):
        if not pipeline.last_run(db, dataset["id"]):
            raise HTTPException(409, "Run the checks first, so answers use clean rows only.")
        try:
            return answer(db, app.state.llm, dataset["id"], dataset["profile"], body.question)
        except CannotAnswer as exc:
            raise HTTPException(422, str(exc)) from exc

    static = Path(os.getenv("STATIC_DIR", Path(__file__).parents[2] / "frontend" / "dist"))
    if static.is_dir():
        app.mount("/", StaticFiles(directory=static, html=True), name="site")
    return app

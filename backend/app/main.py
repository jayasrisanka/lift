"""Lift HTTP API: plan, analyse and explain A/B tests."""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import stats as S
from .analysis import DataError, ExperimentConfig, analyse, read_csv
from .readout import ReadoutWriter
from .simulate import SCENARIOS, config_for, generate, to_csv

log = logging.getLogger("lift")
MAX_UPLOAD = 50 * 1024 * 1024


class PlanIn(BaseModel):
    metric_type: str = Field(default="binary", pattern="^(binary|continuous)$")
    baseline: float = Field(gt=0)
    mde_relative: float = Field(gt=0, le=5)
    daily_users: float = Field(gt=0)
    alpha: float = Field(default=0.05, gt=0, lt=0.5)
    power: float = Field(default=0.8, gt=0.5, lt=1)
    std: float | None = Field(default=None, gt=0)
    n_variants: int = Field(default=2, ge=2, le=10)


@lru_cache(maxsize=4)
def peeking(looks: int) -> dict:
    return S.peeking_simulation(max_looks=looks)


class Registry:
    """Holds experiments in memory; uploads are also saved to disk so they survive restarts."""

    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.items: dict[str, dict] = {}

    def add(
        self,
        exp_id: str,
        cols,
        cfg: ExperimentConfig,
        source: str,
        scenario: str | None = None,
        created_at: str | None = None,
    ) -> dict:
        result = analyse(cols, cfg)
        item = {
            "id": exp_id,
            "name": cfg.name,
            "hypothesis": cfg.hypothesis,
            "source": source,
            "scenario": scenario,
            "expected_verdict": SCENARIOS[scenario].expected_verdict if scenario else None,
            "description": SCENARIOS[scenario].description if scenario else "",
            "created_at": created_at or datetime.now(UTC).isoformat(timespec="seconds"),
            "analysis": result,
            "readout": None,
        }
        self.items[exp_id] = item
        return item

    def load_scenarios(self) -> None:
        for key, sc in SCENARIOS.items():
            self.add(
                key,
                generate(sc),
                ExperimentConfig.from_dict(config_for(sc)),
                "scenario",
                key,
                "2026-12-01T00:00:00+00:00",
            )

    def load_uploads(self) -> None:
        for meta in sorted(self.data_dir.glob("*.json")):
            csv_path = meta.with_suffix(".csv")
            if not csv_path.exists():
                continue
            try:
                info = json.loads(meta.read_text())
                self.add(
                    meta.stem,
                    read_csv(csv_path.read_text()),
                    ExperimentConfig.from_dict(info["config"]),
                    "upload",
                    None,
                    info.get("created_at"),
                )
            except Exception:
                log.exception("Could not load saved experiment %s", meta.stem)

    def save_upload(self, exp_id: str, text: str, cfg: ExperimentConfig, created_at: str) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / f"{exp_id}.csv").write_text(text)
        (self.data_dir / f"{exp_id}.json").write_text(json.dumps({"config": cfg.to_dict(), "created_at": created_at}))

    def delete(self, exp_id: str) -> None:
        self.items.pop(exp_id, None)
        for ext in (".csv", ".json"):
            (self.data_dir / f"{exp_id}{ext}").unlink(missing_ok=True)


def summary(item: dict) -> dict:
    a = item["analysis"]
    p = a["primary"]
    return {
        "id": item["id"],
        "name": item["name"],
        "hypothesis": item["hypothesis"],
        "source": item["source"],
        "scenario": item["scenario"],
        "expected_verdict": item["expected_verdict"],
        "description": item["description"],
        "created_at": item["created_at"],
        "verdict": a["decision"]["verdict"],
        "headline": a["decision"]["headline"],
        "primary_metric": p["metric"],
        "rel_lift": p["rel_lift"],
        "rel_ci": p["rel_ci"],
        "p_value": p["p_value"],
        "users": p["n_control"] + p["n_treatment"],
    }


def create_app(data_dir: Path | None = None) -> FastAPI:
    data_dir = data_dir or Path(os.getenv("LIFT_DATA_DIR", Path(__file__).resolve().parents[1] / ".lift-data"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        reg = Registry(data_dir)
        reg.load_scenarios()
        reg.load_uploads()
        app.state.registry = reg
        app.state.writer = ReadoutWriter()
        log.info("Lift ready: %d experiments (readout: %s)", len(reg.items), app.state.writer.mode)
        yield

    app = FastAPI(title="Lift", version="1.0.0", lifespan=lifespan, description="Plan, analyse and explain A/B tests.")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in os.getenv("LIFT_CORS_ORIGINS", "http://localhost:3000").split(",")],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def reg() -> Registry:
        return app.state.registry

    def get(exp_id: str) -> dict:
        item = reg().items.get(exp_id)
        if not item:
            raise HTTPException(404, f"Experiment '{exp_id}' not found")
        return item

    @app.get("/health")
    def health():
        return {"status": "ok", "experiments": len(reg().items), "readout": app.state.writer.mode}

    @app.get("/experiments")
    def list_experiments():
        items = sorted(reg().items.values(), key=lambda i: (i["source"] != "upload", i["created_at"]), reverse=False)
        uploads = [summary(i) for i in items if i["source"] == "upload"][::-1]
        scenarios = [summary(i) for i in items if i["source"] == "scenario"]
        return uploads + scenarios

    @app.get("/experiments/{exp_id}")
    def experiment(exp_id: str):
        item = get(exp_id)
        return {**summary(item), "analysis": item["analysis"], "readout": item["readout"]}

    @app.post("/experiments", status_code=201)
    async def upload(file: UploadFile = File(...), config: str = Form(...)):
        data = await file.read(MAX_UPLOAD + 1)
        if len(data) > MAX_UPLOAD:
            raise HTTPException(413, "File is larger than 50 MB")
        try:
            cfg = ExperimentConfig.from_dict(json.loads(config))
        except (json.JSONDecodeError, TypeError) as e:
            raise HTTPException(422, f"Invalid config: {e}") from e
        text = data.decode("utf-8-sig", errors="replace")
        try:
            cols = read_csv(text)
            exp_id = re.sub(r"[^a-z0-9]+", "-", cfg.name.lower()).strip("-")[:40] + "-" + uuid.uuid4().hex[:6]
            created = datetime.now(UTC).isoformat(timespec="seconds")
            item = await run_in_threadpool(reg().add, exp_id, cols, cfg, "upload", None, created)
        except DataError as e:
            raise HTTPException(422, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, f"Could not analyse this data: {e}") from e
        reg().save_upload(exp_id, text, cfg, created)
        return summary(item)

    @app.delete("/experiments/{exp_id}", status_code=204)
    def delete(exp_id: str):
        item = get(exp_id)
        if item["source"] != "upload":
            raise HTTPException(400, "Built-in scenarios can't be deleted")
        reg().delete(exp_id)

    @app.post("/experiments/{exp_id}/readout")
    async def readout(exp_id: str):
        item = get(exp_id)
        try:
            result = await run_in_threadpool(app.state.writer.write, item["analysis"])
        except Exception as e:
            log.exception("Readout failed")
            raise HTTPException(502, "The AI analyst is unavailable right now.") from e
        item["readout"] = result
        return result

    @app.get("/scenarios/{key}.csv", response_class=PlainTextResponse)
    def scenario_csv(key: str):
        if key not in SCENARIOS:
            raise HTTPException(404, "Unknown scenario")
        return PlainTextResponse(
            to_csv(generate(SCENARIOS[key])),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{key}.csv"'},
        )

    @app.post("/plan")
    def plan_test(body: PlanIn):
        try:
            return S.plan(**body.model_dump())
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.get("/peeking")
    def peeking_lab(looks: int = 20):
        if not 2 <= looks <= 30:
            raise HTTPException(422, "looks must be between 2 and 30")
        return peeking(looks)

    return app


app = create_app()

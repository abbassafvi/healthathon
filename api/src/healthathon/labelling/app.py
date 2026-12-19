"""
The labelling tool, as a small local web app.

Deliberately not mounted on the clinic API. It is a tool run beside the
clinic by whoever is labelling, it needs no database, and an endpoint
that hands out crops of real prescriptions has no business on the
service that serves patients.

Run it with:

    HEALTHATHON_LABELLING_ROOT=/path/to/set \\
      uv run uvicorn healthathon.labelling.app:app --port 8100

It binds to localhost by default, which is where it should stay.
"""

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from healthathon.labelling.store import Store
from healthathon.training.dataset import LABEL_KINDS, DatasetError, LabelKind
from healthathon.training.molecules import canonical_names

HERE = Path(__file__).parent


def root() -> Path:
    configured = os.environ.get("HEALTHATHON_LABELLING_ROOT")
    if not configured:
        raise HTTPException(503, "HEALTHATHON_LABELLING_ROOT is not set")
    return Path(configured)


class Submission(BaseModel):
    task_id: str
    annotator: str
    kind: LabelKind
    fields: dict[str, str] = {}
    seconds: float = 0.0


app = FastAPI(title="Labelling", docs_url=None, redoc_url=None)


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    return (HERE / "static" / "index.html").read_text(encoding="utf-8")


@app.get("/api/vocabulary")
def vocabulary() -> dict[str, Any]:
    """What the page offers as suggestions. Suggestions, never defaults."""
    return {"kinds": list(LABEL_KINDS), "molecules": list(canonical_names())}


@app.get("/api/next")
def next_task(annotator: str) -> dict[str, Any]:
    if not annotator.strip():
        raise HTTPException(422, "an annotator has to say who they are")
    store = Store(root())
    task = store.next_for(annotator)
    progress = store.progress(annotator)
    return {
        "task": None if task is None else task.__dict__,
        "progress": progress.__dict__,
    }


@app.post("/api/label")
def record(body: Submission) -> dict[str, Any]:
    store = Store(root())
    try:
        store.record(body.task_id, body.annotator, body.kind, body.fields, body.seconds)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except DatasetError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"progress": store.progress(body.annotator).__dict__}


@app.get("/api/crop/{digest}/{name}")
def crop(digest: str, name: str) -> FileResponse:
    """
    One crop. Built from the parts rather than a path, so a request
    cannot walk out of the crops directory.
    """
    if "/" in digest or "/" in name or ".." in digest or ".." in name:
        raise HTTPException(400, "not a crop")
    path = root() / "crops" / digest / name
    if not path.is_file():
        raise HTTPException(404, "no such crop")
    return FileResponse(path, media_type="image/png")

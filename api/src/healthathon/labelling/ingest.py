"""
Turning a folder of pages into crops a person can label.

Detection only, and no database. The labelling tool runs beside the
clinic rather than inside it, so this writes files and nothing else: a
crop per detected region, and a manifest naming them.

The source file name never reaches the manifest. These names are
WhatsApp timestamps and a timestamp says when a real patient was seen.
A page is identified by a digest of its bytes, which groups the regions
of one page without carrying anything about whose page it was.
"""

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image

from healthathon.uploads.agent import DocType
from healthathon.uploads.detector import Box, TextDetector, merge_lines

MANIFEST = "tasks.jsonl"


@dataclass(frozen=True)
class Task:
    """One crop waiting to be labelled."""

    task_id: str
    page_digest: str
    doc_type: DocType
    index: int
    crop_file: str
    x: float
    y: float
    w: float
    h: float


def page_digest(page: Path) -> str:
    return hashlib.sha256(page.read_bytes()).hexdigest()[:16]


def _cut(page: Path, box: Box, out: Path) -> None:
    with Image.open(page) as img:
        frame = img.convert("RGB")
        left, top, right, bottom = box.padded(frame.width, frame.height)
        frame.crop((left, top, right, bottom)).save(out, "PNG")


def ingest_page(page: Path, doc_type: DocType, detector: TextDetector, root: Path) -> list[Task]:
    """
    Detect, merge where the document type merges, cut, and describe.

    A laboratory report is never merged: a value belongs to its own cell,
    and a region spanning a row points at the wrong number. This is the
    same rule the reading pipeline follows, so a crop labelled here is
    the same shape of thing the reader will be asked to read.
    """
    digest = page_digest(page)
    boxes = detector.detect(page)
    if doc_type == "prescription":
        boxes = merge_lines(boxes)

    crops = root / "crops" / digest
    crops.mkdir(parents=True, exist_ok=True)

    tasks: list[Task] = []
    for index, box in enumerate(boxes):
        name = f"{digest}-{index:03d}.png"
        _cut(page, box, crops / name)
        tasks.append(
            Task(
                task_id=f"{digest}:{index}",
                page_digest=digest,
                doc_type=doc_type,
                index=index,
                crop_file=f"{digest}/{name}",
                x=box.x,
                y=box.y,
                w=box.w,
                h=box.h,
            )
        )
    return tasks


def ingest_folder(
    source: Path, doc_type: DocType, detector: TextDetector, root: Path
) -> list[Task]:
    """
    Every page in a folder. Pages already ingested are skipped.

    Skipping is by digest, so running this twice over a folder that
    gained files costs only the new ones, and a page that arrived twice
    under two names is ingested once.
    """
    root.mkdir(parents=True, exist_ok=True)
    manifest = root / MANIFEST
    seen = {t.page_digest for t in read_tasks(root)}

    fresh: list[Task] = []
    for page in sorted(p for p in source.iterdir() if p.is_file()):
        if page_digest(page) in seen:
            continue
        fresh.extend(ingest_page(page, doc_type, detector, root))

    with manifest.open("a", encoding="utf-8") as handle:
        for task in fresh:
            handle.write(json.dumps(asdict(task), sort_keys=True) + "\n")
    return fresh


def read_tasks(root: Path) -> list[Task]:
    """Every task ingested so far, in the order they were written."""
    manifest = root / MANIFEST
    if not manifest.exists():
        return []
    tasks = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if line.strip():
            tasks.append(Task(**json.loads(line)))
    return tasks

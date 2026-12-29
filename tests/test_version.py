import json
import re
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.engine.export import export_dataset
from backend.main import app

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_release_version():
    assert re.fullmatch(r"(?:0|[1-9]\d*)(?:\.(?:0|[1-9]\d*)){2}", VERSION)
    assert f"## [{VERSION}] -" in (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    with TestClient(app) as client:
        assert client.get("/api/health").json()["version"] == VERSION
        assert client.get("/api/config").json()["version"] == VERSION
        assert client.get("/openapi.json").json()["info"]["version"] == VERSION


def test_export_version(tmp_path):
    export_dataset([], None, tmp_path, formats=["json", "xlsx"])
    data = json.loads((tmp_path / "analysis_result.json").read_text(encoding="utf-8"))
    assert data["version"] == VERSION
    workbook = load_workbook(next(tmp_path.glob("*.xlsx")), read_only=True)
    try:
        assert any(VERSION in str(value) for sheet in workbook for row in sheet.values for value in row)
    finally:
        workbook.close()

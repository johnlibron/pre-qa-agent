import json
from pathlib import Path

from app import parity

FIXTURE = Path(__file__).parents[2] / "frontend" / "src" / "test" / "offline-parity.json"


def test_the_browsers_parity_cases_match_the_server():
    # the web app's copy of the code checks is tested against this file
    assert json.loads(FIXTURE.read_text()) == json.loads(json.dumps(parity.build())), (
        "offline-parity.json is out of date: python -m app.parity > ../frontend/src/test/offline-parity.json"
    )


def test_the_report_detail_carries_the_record_the_code_checks_read(client):
    detail = client.get("/reports/EXP-1002").json()
    assert detail["record"]["type"] == detail["report"]["type"]
    assert detail["record"]["sections"] == {s["id"]: s["body"] for s in detail["report"]["sections"]}
    assert set(detail["record"]) == {"type", "tags", "client", "fields", "sections", "text", "attachments", "photos"}

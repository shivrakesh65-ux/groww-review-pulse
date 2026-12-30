import json
import socket
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.pulse import THEMES, build, safe_quote, to_html, to_text
from app.reviews import ExportError, parse_csv, scrub

SAMPLE = (Path(__file__).parent.parent / "data/sample_reviews.csv").read_bytes()
client = TestClient(app)


def test_sample_pulse_meets_brief():
    reviews, _ = parse_csv(SAMPLE)
    p = build(reviews)
    assert len(THEMES) <= 5 and len(p["themes"][:3]) == 3
    assert len(p["quotes"]) == 3 and len(p["actions"]) == 3 and p["words"] <= 250
    assert all(any(q["text"] in r.text for r in reviews) for q in p["quotes"])
    assert sum(t["count"] for t in p["themes"]) == p["reviews"]


@pytest.mark.parametrize("raw,leak", [
    ("mail me at a.b@x.co.in", "a.b"), ("mail a b at gmail dot com", "gmail dot"), ("call +91 98765 43210 now", "98765"),
    ("call 98765.43210", "98765"), ("pay asha@okaxis", "asha"), ("pay asha@icici", "asha"), ("see @asha_r", "asha"),
    ("My name is Asha Rao ok", "Asha"), ("my name is asha and it hangs", "asha"), ("MY NAME IS ASHA RAO", "ASHA"),
    ("I am Rahul Verma, it hangs", "Rahul"), ("Fix it. Regards, Asha Rao", "Asha"), ("Fix it. Thanks Asha", "Asha"),
    ("Fix it - Asha Rao", "Asha"), ("Mr. Sharma was rude", "Sharma"), ("executive Priya was rude", "Priya"),
    ("ticket 1234567", "1234567"), ("ticket #48291", "48291"), ("PAN abcde1234f", "abcde1234f"),
    ("aadhaar 1234 5678 9012", "1234"), ("IMEI 356938035643809", "35693"), ("device id a1b2c3d4e5f6a7b8", "a1b2c3"),
    ("folio 1234567/89", "1234567"), ("UTR HDFCN52026123456", "52026"), ("IP 192.168.10.24", "192.168")])
def test_scrub(raw, leak):
    assert leak not in scrub(raw)


@pytest.mark.parametrize("text", ["I waited 5 days and lost Rs 1,50,000 in F&O", "Thanks Groww Team", "I am very disappointed with the app"])
def test_scrub_keeps_ordinary_text(text):
    assert scrub(text) == text


@pytest.mark.parametrize("q,ok", [
    ("The app hangs when I sell on NSE", True), ("The agent told Priya that the app hangs", False),
    ("Priya said the app hangs every day", False), ("The app hangs for client 48291 every day", False)])
def test_quotes_fail_closed(q, ok):
    assert safe_quote(q) is ok


def test_username_column_never_reaches_output():
    raw = b"date,rating,username,text\n2026-12-01,1,Secret Person,The app hangs when I sell shares\n"
    r = client.post("/api/pulse", files={"file": ("a.csv", raw)})
    assert r.status_code == 200 and "Secret" not in r.text


def test_play_console_utf16():
    raw = "Star Rating,Review Text,Review Submit Date and Time\n2,The app is slow today again,2026-12-01T10:00:00Z\n".encode("utf-16")
    assert parse_csv(raw)[0][0].rating == 2


def test_window_and_errors():
    raw = b"date,rating,text\n2026-12-01,1,app hangs\n2026-01-01,1,old one\n"
    assert build(parse_csv(raw)[0])["reviews"] == 1
    with pytest.raises(ExportError):
        parse_csv(b"foo,bar\n1,2\n")
    assert client.post("/api/pulse", files={"file": ("a.csv", b"\xff\x00\x81")}).status_code == 422
    assert client.post("/api/pulse", files={"file": ("a.csv", SAMPLE)}, data={"weeks": 99}).status_code == 422
    assert client.post("/api/pulse", files={"file": ("a.csv", b"x" * (5 * 1024 * 1024 + 1))}).status_code == 413


def test_html_is_escaped():
    raw = b"date,rating,text\n2026-12-01,1,the app hangs <script>x</script> every day\n"
    assert "<script" not in to_html(build(parse_csv(raw)[0]))


def test_published_pulses():
    r = client.get("/api/pulse/latest").json()
    assert len(r["text"].split()) <= 250
    assert sum(t["count"] for t in r["pulse"]["themes"]) == r["pulse"]["reviews"]
    assert client.get("/").status_code == 200 and client.get("/health").json()["status"] == "ok"


def test_delivery_off_by_default():
    assert client.post("/api/deliver", files={"file": ("a.csv", SAMPLE)}).status_code == 503


def test_delivery_through_mcp(monkeypatch):
    """Runs a real local MCP server and checks the Doc then draft calls."""
    import uvicorn
    from mcp.server.mcpserver import MCPServer
    calls, srv = [], MCPServer("stub")

    @srv.tool()
    def create_file(title: str, textContent: str, contentMimeType: str) -> str:
        calls.append(("doc", title, textContent))
        return json.dumps({"viewUrl": "https://docs.example/d/1"})

    @srv.tool()
    def create_draft(to: list[str], subject: str, htmlBody: str) -> str:
        calls.append(("draft", to, htmlBody))
        return json.dumps({"viewUrl": "https://mail.example/1"})

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(srv.streamable_http_app(), port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    for k in ("DOCS_MCP_URL", "GMAIL_MCP_URL"):
        monkeypatch.setenv(k, f"http://127.0.0.1:{port}/mcp")
    monkeypatch.setenv("PULSE_RECIPIENT", "me@example.com")
    monkeypatch.setenv("DELIVER_TOKEN", "t0k")
    f = {"file": ("a.csv", SAMPLE)}
    assert client.post("/api/deliver", files=f).status_code == 401
    r = client.post("/api/deliver", files=f, headers={"X-Deliver-Token": "t0k"})
    server.should_exit = True
    assert r.status_code == 200, r.text
    assert r.json() == {"doc": "https://docs.example/d/1", "draft": "https://mail.example/1"}
    assert [c[0] for c in calls] == ["doc", "draft"]
    assert calls[1][1] == ["me@example.com"] and "https://docs.example/d/1" in calls[1][2]


def test_published_counts_match_ratings_file():
    import csv
    root = Path(__file__).parent.parent / "data"
    rows = list(csv.DictReader((root / "ratings_2026-12-30.csv").open()))
    p = json.loads((root / "pulses/2026-12-30.json").read_text())
    assert set(rows[0]) == {"store", "date", "rating", "theme"} and len(rows) == p["reviews"]
    for t in p["themes"]:
        assert t["count"] == sum(r["theme"] == t["id"] for r in rows)
    assert p["low_share"] == round(100 * sum(int(r["rating"]) <= 2 for r in rows) / len(rows))

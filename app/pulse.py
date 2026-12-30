"""Theme reviews and compose the one-page pulse. Deterministic: no invented text."""
import json
import re
from collections import Counter
from datetime import timedelta
from html import escape
from pathlib import Path

from .reviews import ExportError, Review

THEMES = json.loads((Path(__file__).parent / "themes.json").read_text("utf-8"))
assert len(THEMES) <= 5
RX = {t["id"]: [re.compile(p, re.I) for p in t["patterns"]] for t in THEMES}
BY_ID = {t["id"]: t for t in THEMES}
WORD_LIMIT = 250


def classify(text: str) -> str:
    """Theme with the most distinct pattern hits; ties go to file order, no hits to usability."""
    best, top = "usability", 0
    for t in THEMES:
        n = sum(bool(rx.search(text)) for rx in RX[t["id"]])
        if n > top:
            best, top = t["id"], n
    return best


def _issue(theme: dict, reviews: list[Review]) -> tuple[dict, int]:
    hits = Counter({i: sum(bool(re.search(x["pattern"], r.full, re.I)) for r in reviews)
                    for i, x in enumerate(theme["issues"])})
    i, n = max(hits.items(), key=lambda kv: (kv[1], -kv[0]))
    return theme["issues"][i], n


# Quotes fail closed: any unexpected capitalised word could be a name, so the sentence is dropped.
STARTERS = set("""a after all also am an and app application are as at bad because best but can cannot charts customer
don't dont even every everything excellent for good great groww had has have he how i i'm i've if in indicators is it it's
its just love more most my need needs no not of on once one only order orders our please pls poor sample since slow so some
support that the their then there these they this to too trading unable very was we what when whenever while why
withdrawal with worst would you your""".split())
KNOWN = set("""groww sample i i'm i've f&o fno ipo ipos us usd sip sips kyc sl tp ui ux upi mtf nse bse nifty banknifty sensex sebi
etf etfs p&l pnl xirr otp pin ai app india indian android iphone google play tradingview zerodha""".split())


def safe_quote(q: str) -> bool:
    words = [w.strip("\"'(),:;!?*-.") for w in q.split()]
    if "[" in q or re.search(r"\d{4,}|@", q) or re.search(r"\b(name|myself|mr|mrs|ms|dr)\b", q, re.I):
        return False
    if words[0].lower() not in STARTERS:
        return False
    # The word after a "SAMPLE:" label starts a sentence, so a capital is expected there.
    rest = words[2:] if words[0] == "SAMPLE" else words[1:]
    return all(not w[:1].isupper() or w.lower() in KNOWN for w in rest)


def _quote(theme_id: str, reviews: list[Review]) -> dict | None:
    """Newest short sentence that shows the theme. Always an exact slice of the review text."""
    issue = theme_id != "usability"
    ranked = sorted(reviews, key=lambda r: (issue and r.rating > 2, -r.date.toordinal()))
    for r in ranked:
        for m in re.finditer(r"[^.!?\n]+", r.text):
            q = m.group().strip(" ,;:-\"'")
            if 5 <= len(q.split()) <= 14 and safe_quote(q) and any(x.search(q) for x in RX[theme_id]):
                return {"text": q, "rating": r.rating, "date": r.date.isoformat()}
    return None


def build(reviews: list[Review], weeks: int = 12, skipped: int = 0) -> dict:
    if not 8 <= weeks <= 12:
        raise ExportError("Choose a window of 8 to 12 weeks.")
    end = max(r.date for r in reviews)
    rows = [r for r in reviews if r.date > end - timedelta(weeks=weeks)]
    groups: dict[str, list[Review]] = {t["id"]: [] for t in THEMES}
    for r in rows:
        groups[classify(r.full)].append(r)
    order = sorted((t for t in groups if groups[t]), key=lambda t: -len(groups[t]))
    themes = []
    for tid in order:
        g = groups[tid]
        issue, n = _issue(BY_ID[tid], g)
        themes.append({"id": tid, "name": BY_ID[tid]["name"], "count": len(g),
                       "share": round(100 * len(g) / len(rows)),
                       "avg_rating": round(sum(r.rating for r in g) / len(g), 1),
                       "detail": f"Most common: {issue['label']} ({n})." if n else "Mixed feedback.",
                       "action": issue["action"], "quote": _quote(tid, g)})
    top = themes[:3]
    pulse = {
        "date": end.isoformat(), "from": min(r.date for r in rows).isoformat(), "to": end.isoformat(),
        "reviews": len(rows), "skipped": skipped,
        "low_share": round(100 * sum(r.rating <= 2 for r in rows) / len(rows)),
        "summary": f"{top[0]['name']} is the largest theme this period.",
        "source": "Uploaded review export", "method": "Keyword rules", "themes": themes,
        "quotes": [t["quote"] for t in top if t["quote"]],
        "actions": [{"theme": t["name"], "text": t["action"]} for t in top],
    }
    pulse["words"] = len(to_text(pulse).split())
    if pulse["words"] > WORD_LIMIT:
        raise ExportError("The note went over 250 words.")
    return pulse


def _parts(p: dict) -> dict:
    rest = "; ".join(f"{t['name']} ({t['count']})" for t in p["themes"][3:])
    return {
        "title": f"Groww Weekly Review Pulse: {p['date']}",
        "intro": f"{p['summary']} Based on {p['reviews']} reviews, {p['from']} to {p['to']}. {p['low_share']}% are 1-2 stars.",
        "Top themes": [f"{t['name']} ({t['count']}, {t['share']}%). {t['detail']}" for t in p["themes"][:3]],
        "rest": f"Also seen: {rest}." if rest else "",
        "What users said": [f"\"{q['text']}\" ({q['rating']}-star review, {q['date']})" for q in p["quotes"]],
        "What to do next": [f"{a['theme']}: {a['text']}" for a in p["actions"]],
    }


SECTIONS = ("Top themes", "What users said", "What to do next")


def to_text(p: dict) -> str:
    x = _parts(p)
    out = [x["title"], x["intro"]]
    for s in SECTIONS:
        out += [s, *(f"- {i}" for i in x[s])]
        if s == "Top themes" and x["rest"]:
            out.append(x["rest"])
    return "\n".join(out)


def to_html(p: dict, link: str = "") -> str:
    x = _parts(p)
    h = [f'<p><a href="{escape(link)}">Open the pulse in Google Docs</a></p>'] if link else []
    h += [f"<h1>{escape(x['title'])}</h1><p>{escape(x['intro'])}</p>"]
    for s in SECTIONS:
        tag = "ul" if s == "What users said" else "ol"
        h.append(f"<h2>{s}</h2><{tag}>" + "".join(f"<li>{escape(i)}</li>" for i in x[s]) + f"</{tag}>")
        if s == "Top themes" and x["rest"]:
            h.append(f"<p>{escape(x['rest'])}</p>")
    return "".join(h)

"""Deliver the pulse through MCP servers. No Google REST calls and no OAuth code here."""
import json
import os
import re

from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from .pulse import to_html


class DeliveryError(RuntimeError):
    pass


def configured() -> bool:
    return all(os.getenv(k) for k in ("DOCS_MCP_URL", "GMAIL_MCP_URL", "PULSE_RECIPIENT", "DELIVER_TOKEN"))


async def _call(prefix: str, tool: str, args: dict) -> dict:
    token = os.getenv(f"{prefix}_MCP_TOKEN")
    headers = {"Authorization": f"Bearer {token}"} if token else None
    async with create_mcp_http_client(headers=headers) as http:
        async with streamable_http_client(os.environ[f"{prefix}_MCP_URL"], http_client=http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                result = await session.call_tool(tool, args)
    text = "".join(getattr(c, "text", "") for c in result.content)
    if getattr(result, "is_error", False) or getattr(result, "isError", False):
        raise DeliveryError(f"The {prefix.title()} MCP server refused {tool}.")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"https://\S+", text)
        return {"viewUrl": m.group() if m else ""}


async def deliver(pulse: dict) -> dict:
    """Create the Doc, then a draft that links to it. Never sends."""
    title = f"Groww Weekly Review Pulse - {pulse['date']}"
    doc = await _call("DOCS", os.getenv("DOCS_MCP_TOOL", "create_file"),
                      {"title": title, "textContent": to_html(pulse), "contentMimeType": "text/html"})
    link = doc.get("viewUrl", "")
    draft = await _call("GMAIL", os.getenv("GMAIL_MCP_TOOL", "create_draft"),
                        {"to": [os.environ["PULSE_RECIPIENT"]], "subject": title, "htmlBody": to_html(pulse, link)})
    return {"doc": link, "draft": draft.get("viewUrl", "")}

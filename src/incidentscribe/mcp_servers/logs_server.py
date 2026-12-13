"""Read the simulator's logs, exposing them as MCP tools over stdio."""

import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta

_LINE = re.compile(r"^(\S+) (DEBUG|INFO|WARN|ERROR) \[([^\]]+)\] (.*)$")
_IDENTIFIERS = re.compile(r"\b(?:0x[0-9a-f]+|\d+)\b", re.I)
_SERVICE = re.compile(r"^[A-Za-z0-9_-]+$")


def _records(service: str, since_minutes: int):
    from incidentscribe.config import settings

    if not _SERVICE.fullmatch(service) or since_minutes < 0:
        raise ValueError("invalid service or time window")
    path = settings.logs_path / service / "app.log"
    if not path.parent.is_dir():
        raise ValueError("unknown service")
    cutoff = datetime.now(UTC) - timedelta(minutes=since_minutes)
    if not path.exists():
        return
    with path.open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            match = _LINE.match(line.rstrip("\n"))
            if not match or match.group(3) != service:
                continue
            try:
                ts = datetime.fromisoformat(match.group(1).replace("Z", "+00:00"))
                if ts.tzinfo is None or ts < cutoff:
                    continue
            except ValueError:
                continue
            yield {
                "ts": ts.astimezone(UTC).isoformat(),
                "level": match.group(2),
                "message": match.group(4)[:2000],
            }


def search_logs(service: str, query: str, since_minutes: int = 30, limit: int = 200) -> dict:
    if not 1 <= limit <= 200:
        raise ValueError("limit must be between 1 and 200")
    found = []
    scanned = 0
    matches = 0
    for item in _records(service, since_minutes):
        scanned += 1
        if query.casefold() in item["message"].casefold():
            matches += 1
            if len(found) < limit:
                found.append(item)
    return {"lines": found, "truncated": matches > limit, "scanned": scanned}


def error_summary(service: str, since_minutes: int = 30) -> dict:
    groups = defaultdict(list)
    for item in _records(service, since_minutes):
        if item["level"] == "ERROR":
            groups[_IDENTIFIERS.sub("<number>", item["message"])].append(item["ts"])
    errors = [
        {
            "message": message[:2000],
            "count": len(times),
            "first_seen": min(times),
            "last_seen": max(times),
        }
        for message, times in groups.items()
    ]
    errors.sort(key=lambda item: (-item["count"], item["message"]))
    return {"errors": errors[:20], "total": sum(len(times) for times in groups.values())}


def main():
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError:  # MCP SDK 1.x
        from mcp.server.fastmcp import FastMCP as MCPServer

    mcp = MCPServer("logs")
    mcp.tool()(search_logs)
    mcp.tool()(error_summary)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()

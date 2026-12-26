"""Live reports only. The creator records editorial decisions separately from YouTube data."""

from datetime import date, timedelta

from pydantic import Field

from .models import Strict, Style, dump, read
from .youtube import clean, identity, session


class Direction(Strict):
    topic: str = Field(default="", max_length=90)
    hook: str = Field(default="", max_length=220)
    style: Style
    visual: str = Field(default="", max_length=200)


def watch(q, jid, client=None):
    clean(q)
    p = q.path(jid)
    if q.job(jid)["status"] != "uploaded" or not (p / "transfer.json").exists():
        raise ValueError("No recent upload on record.")
    client = client or session("analytics")
    if identity(client)["id"] != read(p / "approval.json")["channel"]:
        raise ValueError("Connect the channel that owns this video.")
    video = read(p / "transfer.json")["video"]

    def report(metrics, **params):
        r = client.get(
            "https://youtubeanalytics.googleapis.com/v2/reports",
            params={
                "ids": "channel==MINE",
                "startDate": (date.today() - timedelta(days=28)).isoformat(),
                "endDate": date.today().isoformat(),
                "filters": "video==" + video,
                "metrics": metrics,
                **params,
            },
            timeout=30,
        )
        r.raise_for_status()
        data = r.json()
        return {
            "columns": [v["name"] for v in data.get("columnHeaders", [])],
            "rows": data.get("rows", []),
        }

    return {
        "source": "YouTube Analytics",
        "period": "Last 28 days, where available",
        "summary": report("engagedViews,views,averageViewDuration,averageViewPercentage"),
        "retention": report("audienceWatchRatio", dimensions="elapsedVideoTimeRatio"),
    }


def direct(cfg, direction):
    dump(cfg.state / "editor.json", direction)

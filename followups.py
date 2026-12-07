"""Next-tickets list: open issues grouped by owner label, as Markdown.

Reads a JSON export of open issues and groups them by owner label
(agent-ready, operator, needs-human, james). An issue with no owner label, or
with more than one, goes in "Fix the labels". Other labels (status:*,
claimed:*, public-lane, and so on) are markers and do not decide the group.

Make the input with:
    gh issue list --state open --limit 200 --json number,title,labels,assignees,updatedAt > open_issues.json

Without --limit, gh returns only the first 30 open issues, so the list would be
silently incomplete.

Usage:
    python followups.py --input open_issues.json [--now 2026-12-07T00:00:00Z]
"""

from __future__ import annotations

import argparse
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any


OWNER_LABELS = ("agent-ready", "operator", "needs-human", "james")
FIX_GROUP = "Fix the labels"
GROUPS = (*OWNER_LABELS, FIX_GROUP)
QUIET_AFTER = timedelta(days=7)


class FollowupsError(Exception):
    """A condition that stops the run with a clear message and exit code 2."""


def parse_time(text: object, what: str) -> datetime:
    """Read an ISO 8601 time that names its timezone (such as a trailing Z) and return it in UTC."""
    if not isinstance(text, str):
        raise FollowupsError(f"{what} must be an ISO 8601 time, e.g. 2026-12-07T00:00:00Z")
    try:
        value = datetime.fromisoformat(text)
    except ValueError as exc:
        raise FollowupsError(f"{what} is not an ISO 8601 time: {text!r}") from exc
    if value.tzinfo is None:
        raise FollowupsError(f"{what} must include a timezone, e.g. a trailing Z: {text!r}")
    return value.astimezone(timezone.utc)


def _list_of_text(items: object, key: str) -> bool:
    """True if items is a list of objects that each have a text value under key."""
    return isinstance(items, list) and all(isinstance(item, dict) and isinstance(item.get(key), str) for item in items)


def load_issues(path: Path) -> list[dict[str, Any]]:
    """Read the gh export without changing it, and refuse anything that is not a valid issue list."""
    try:
        issues = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FollowupsError(f"cannot read input file {path}: {exc}") from exc
    if not isinstance(issues, list):
        raise FollowupsError(f"input file {path} must contain a JSON list of issues")
    for index, issue in enumerate(issues):
        where = f"issues[{index}]"
        if not isinstance(issue, dict):
            raise FollowupsError(f"{where} must be a JSON object")
        for field in ("number", "title", "labels", "assignees", "updatedAt"):
            if field not in issue:
                raise FollowupsError(f"{where} is missing required field {field!r}")
        if not isinstance(issue["number"], int) or isinstance(issue["number"], bool):
            raise FollowupsError(f"{where} 'number' must be an integer")
        if not isinstance(issue["title"], str):
            raise FollowupsError(f"{where} 'title' must be text")
        if not _list_of_text(issue["labels"], "name"):
            raise FollowupsError(f"{where} 'labels' must be a list of objects with a text 'name'")
        if not _list_of_text(issue["assignees"], "login"):
            raise FollowupsError(f"{where} 'assignees' must be a list of objects with a text 'login'")
        parse_time(issue["updatedAt"], f"{where} 'updatedAt'")
    return issues


def owner_labels(issue: dict[str, Any]) -> list[str]:
    """Return the owner labels on the issue, once each, in the fixed group order."""
    names = {label["name"] for label in issue["labels"]}
    return [label for label in OWNER_LABELS if label in names]


def owner_group(issue: dict[str, Any]) -> str:
    """Return the issue's group: its owner label if it has exactly one, otherwise "Fix the labels"."""
    found = owner_labels(issue)
    return found[0] if len(found) == 1 else FIX_GROUP


def format_assignees(issue: dict[str, Any]) -> str:
    """Return the assignee logins sorted alphabetically and comma-separated, or "unclaimed" if none."""
    logins = sorted({assignee["login"] for assignee in issue["assignees"]}, key=lambda login: (login.lower(), login))
    return ", ".join(logins) if logins else "unclaimed"


def group_issues(issues: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Put every issue in exactly one group. Every group is present, even when it is empty."""
    groups: dict[str, list[dict[str, Any]]] = {name: [] for name in GROUPS}
    for issue in issues:
        groups[owner_group(issue)].append(issue)
    return groups


def is_quiet(issue: dict[str, Any], now: datetime) -> bool:
    """True if the issue has not been updated for 7 days or more before now."""
    return now - parse_time(issue["updatedAt"], "updatedAt") >= QUIET_AFTER


def sort_group(name: str, issues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order a group by issue number; in agent-ready, unclaimed issues come first."""
    if name == "agent-ready":
        return sorted(issues, key=lambda issue: (bool(issue["assignees"]), issue["number"]))
    return sorted(issues, key=lambda issue: issue["number"])


def render_line(name: str, issue: dict[str, Any], now: datetime) -> str:
    """Return one Markdown list line, e.g. "- #12 Title (unclaimed, quiet)"."""
    notes = format_assignees(issue)
    if is_quiet(issue, now):
        notes += ", quiet"
    if name == FIX_GROUP:
        found = owner_labels(issue)
        notes += "; owner labels: " + ", ".join(found) if found else "; no owner label"
    return f"- #{issue['number']} {issue['title']} ({notes})"


def render(issues: list[dict[str, Any]], now: datetime) -> str:
    """Return the whole Markdown list. The same issues and now always give the same text."""
    lines = [f"# Next tickets ({now.date().isoformat()})"]
    for name, members in group_issues(issues).items():
        lines += ["", f"## {name}", ""]
        lines += [render_line(name, issue, now) for issue in sort_group(name, members)] or ["_None._"]
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Print open issues grouped by owner label, as Markdown.")
    parser.add_argument("--input", type=Path, required=True, help="JSON file from gh issue list (see the module docstring)")
    parser.add_argument("--now", help="time to compute 'quiet' against, ISO 8601, e.g. 2026-12-07T00:00:00Z (default: current UTC time)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        now = parse_time(args.now, "--now") if args.now is not None else datetime.now(timezone.utc)
        text = render(load_issues(args.input), now)
    except FollowupsError as exc:
        print(f"followups: {exc}", file=sys.stderr)
        return 2
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())

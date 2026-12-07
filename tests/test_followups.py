from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FOLLOWUPS = ROOT / "followups.py"
FIXTURE = ROOT / "tests" / "fixtures" / "followups" / "open_issues.json"
NOW = "2026-12-07T00:00:00Z"

EXPECTED = """\
# Next tickets (2026-12-07)

## agent-ready

- #5 Write a test for the empty sample file (unclaimed)
- #8 Add a lint check for trailing spaces (unclaimed, quiet)
- #3 Fix a typo in the demo readme (demo-ana)

## operator

- #11 Weekly report for the demo lane (demo-ana, demo-ben)

## needs-human

- #14 Rotate the demo service token (unclaimed, quiet)

## james

- #17 Decide the pricing page wording (demo-cy)

## Fix the labels

- #20 Tidy the sample folder layout (unclaimed, quiet; no owner label)
- #22 Add a dark theme to the demo dashboard (unclaimed; owner labels: agent-ready, needs-human)
"""


def issue(number: int, labels: list[str], logins: list[str] = (), updated: str = "2026-12-06T00:00:00Z") -> dict[str, object]:
    """Build one synthetic issue in the shape gh issue list --json returns."""
    return {
        "number": number,
        "title": f"Demo task {number}",
        "labels": [{"name": name} for name in labels],
        "assignees": [{"login": login} for login in logins],
        "updatedAt": updated,
    }


def section(output: str, name: str) -> list[str]:
    """Return the non-blank lines under the "## <name>" heading, up to the next heading."""
    lines = output.splitlines()
    start = lines.index(f"## {name}") + 1
    body: list[str] = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        if line:
            body.append(line)
    return body


class FollowupsTests(unittest.TestCase):
    """Run followups.py as a command on synthetic issue lists."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def write_input(self, data: object, name: str = "issues.json") -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")
        return path

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(FOLLOWUPS), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )

    def render(self, issues: list[dict[str, object]], now: str = NOW) -> str:
        result = self.run_cli("--input", str(self.write_input(issues)), "--now", now)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_fixture_output_matches_the_expected_list(self) -> None:
        result = self.run_cli("--input", str(FIXTURE), "--now", NOW)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, EXPECTED)
        self.assertEqual(result.stderr, "")

    def test_issue_without_owner_label_goes_to_fix_the_labels(self) -> None:
        output = self.render([issue(1, ["public-lane", "status:needs-review"])])
        self.assertEqual(section(output, "Fix the labels"), ["- #1 Demo task 1 (unclaimed; no owner label)"])
        for name in ("agent-ready", "operator", "needs-human", "james"):
            self.assertEqual(section(output, name), ["_None._"])

    def test_issue_with_two_owner_labels_goes_only_to_fix_the_labels(self) -> None:
        output = self.render([issue(1, ["james", "operator"])])
        self.assertEqual(section(output, "Fix the labels"), ["- #1 Demo task 1 (unclaimed; owner labels: operator, james)"])
        self.assertEqual(section(output, "operator"), ["_None._"])
        self.assertEqual(section(output, "james"), ["_None._"])

    def test_each_single_owner_label_goes_to_its_own_group(self) -> None:
        output = self.render([issue(1, ["agent-ready"]), issue(2, ["operator"]), issue(3, ["needs-human"]), issue(4, ["james"])])
        self.assertEqual(section(output, "agent-ready"), ["- #1 Demo task 1 (unclaimed)"])
        self.assertEqual(section(output, "operator"), ["- #2 Demo task 2 (unclaimed)"])
        self.assertEqual(section(output, "needs-human"), ["- #3 Demo task 3 (unclaimed)"])
        self.assertEqual(section(output, "james"), ["- #4 Demo task 4 (unclaimed)"])
        self.assertEqual(section(output, "Fix the labels"), ["_None._"])

    def test_unclaimed_agent_ready_issues_come_first_each_part_by_number(self) -> None:
        output = self.render([
            issue(9, ["agent-ready"]),
            issue(2, ["agent-ready"], ["demo-ana"]),
            issue(7, ["agent-ready"], ["demo-ben"]),
            issue(4, ["agent-ready"]),
        ])
        numbers = [line.split()[1] for line in section(output, "agent-ready")]
        self.assertEqual(numbers, ["#4", "#9", "#2", "#7"])

    def test_other_groups_are_ordered_by_number_only(self) -> None:
        output = self.render([issue(9, ["operator"]), issue(2, ["operator"], ["demo-ana"]), issue(4, ["operator"])])
        numbers = [line.split()[1] for line in section(output, "operator")]
        self.assertEqual(numbers, ["#2", "#4", "#9"])

    def test_assignees_are_sorted_and_comma_separated(self) -> None:
        output = self.render([issue(1, ["operator"], ["demo-cy", "demo-ana", "demo-ben"])])
        self.assertEqual(section(output, "operator"), ["- #1 Demo task 1 (demo-ana, demo-ben, demo-cy)"])

    def test_exactly_seven_days_is_quiet_and_six_days_23_hours_is_not(self) -> None:
        output = self.render([
            issue(1, ["needs-human"], updated="2026-11-30T00:00:00Z"),
            issue(2, ["needs-human"], updated="2026-11-30T01:00:00Z"),
        ])
        self.assertEqual(
            section(output, "needs-human"),
            ["- #1 Demo task 1 (unclaimed, quiet)", "- #2 Demo task 2 (unclaimed)"],
        )

    def test_heading_names_the_now_date(self) -> None:
        output = self.render([], now="2027-01-15T23:59:00Z")
        self.assertTrue(output.startswith("# Next tickets (2027-01-15)\n"))

    def test_empty_input_prints_every_group_with_none(self) -> None:
        output = self.render([])
        for name in ("agent-ready", "operator", "needs-human", "james", "Fix the labels"):
            self.assertEqual(section(output, name), ["_None._"])

    def test_two_runs_give_byte_identical_output(self) -> None:
        runs = [
            subprocess.run([sys.executable, str(FOLLOWUPS), "--input", str(FIXTURE), "--now", NOW], capture_output=True)
            for _ in range(2)
        ]
        self.assertEqual(runs[0].returncode, 0, runs[0].stderr)
        self.assertEqual(runs[0].stdout, runs[1].stdout)
        self.assertNotIn(b"\r", runs[0].stdout)

    def assert_clean_error(self, result: subprocess.CompletedProcess[str], text: str) -> None:
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(len(result.stderr.strip().splitlines()), 1, result.stderr)
        self.assertTrue(result.stderr.startswith("followups: "), result.stderr)
        self.assertIn(text, result.stderr)

    def test_missing_input_file_exits_2(self) -> None:
        self.assert_clean_error(self.run_cli("--input", str(self.tmp / "missing.json"), "--now", NOW), "cannot read input file")

    def test_invalid_json_exits_2(self) -> None:
        path = self.tmp / "broken.json"
        path.write_text("[{not json", encoding="utf-8")
        self.assert_clean_error(self.run_cli("--input", str(path), "--now", NOW), "cannot read input file")

    def test_top_level_that_is_not_a_list_exits_2(self) -> None:
        path = self.write_input({"issues": []})
        self.assert_clean_error(self.run_cli("--input", str(path), "--now", NOW), "must contain a JSON list")

    def test_issue_missing_a_required_field_exits_2(self) -> None:
        for field in ("number", "title", "labels", "assignees", "updatedAt"):
            with self.subTest(field=field):
                broken = issue(1, ["agent-ready"])
                del broken[field]
                path = self.write_input([broken])
                self.assert_clean_error(self.run_cli("--input", str(path), "--now", NOW), f"missing required field '{field}'")

    def test_bad_now_exits_2(self) -> None:
        path = self.write_input([])
        for bad in ("yesterday", "2026-12-07"):
            with self.subTest(now=bad):
                self.assert_clean_error(self.run_cli("--input", str(path), "--now", bad), "--now")


if __name__ == "__main__":
    unittest.main()

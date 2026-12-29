import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import collect_github
import compute
from events import CONTRACT, config, validate

CFG = {**config(), "sources": ["pull_request", "deployment"]}


def node(number, merged, branch="feature"):
    return {"number": number, "title": "Change", "headRefName": branch, "baseRefName": "main",
            "createdAt": merged, "mergedAt": merged, "updatedAt": merged,
            "additions": 1, "deletions": 0, "changedFiles": 1, "mergeCommit": {"oid": f"sha{number}"},
            "author": {"login": "a", "__typename": "User"}, "labels": {"nodes": []},
            "commits": {"nodes": [{"commit": {"committedDate": merged}}]}, "reviews": {"nodes": []}}


def run(number, sha, finished, conclusion="success", event="push"):
    return {"id": number, "head_sha": sha, "updated_at": finished, "conclusion": conclusion, "event": event}


class Deployments(unittest.TestCase):
    def collect(self, mode, prs, runs=()):
        """Run collect() against a fake GitHub. Runs are split in two pages."""
        def gh(*args):
            if "graphql" in args:
                return {"data": {"repository": {
                    "defaultBranchRef": {"name": "main"},
                    "pullRequests": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": prs}}}}
            if "/actions/workflows/deploy.yml/runs" in args[-1]:
                return [{"workflow_runs": list(runs[:1])}, {"workflow_runs": list(runs[1:])}]
            return [[]]

        with mock.patch.object(collect_github, "gh", gh):
            events = list(collect_github.collect("o/r", "2026-10-26", mode, "deploy.yml"))
        for event in events:
            validate(event)
        return events

    def deployments(self, *args):
        return [e for e in self.collect(*args) if e["type"] == "deployment"]

    def test_only_successful_runs_count(self):
        runs = [run(1, "sha1", "2026-11-24T10:00:00Z", "failure"),
                run(2, "sha1", "2026-11-24T11:00:00Z", "skipped"),
                run(3, "sha1", "2026-11-24T12:00:00Z")]
        found = self.deployments("workflow", [node(1, "2026-11-24T09:00:00Z")], runs)
        self.assertEqual([d["id"] for d in found], ["run-3"])

    def test_a_run_for_an_open_pr_is_not_production(self):
        runs = [run(1, "sha1", "2026-11-24T10:00:00Z", event="pull_request")]
        self.assertEqual(self.deployments("workflow", [node(1, "2026-11-24T09:00:00Z")], runs), [])

    def test_a_pr_waits_for_the_first_deployment_that_works(self):
        events = self.collect("workflow", [node(1, "2026-11-23T09:00:00Z")],
                              [run(1, "sha1", "2026-11-23T09:10:00Z", "failure"),
                               run(2, "sha1", "2026-11-28T09:00:00Z")])
        data = {kind: [e for e in events if e["type"] == kind] for kind in CONTRACT}
        metrics = compute.build(data, date(2026, 11, 25), CFG)["metrics"]
        self.assertEqual(metrics["lead_time"]["value"], 5 * 24)

    def test_a_hotfix_is_still_recognised(self):
        prs = [node(2, "2026-11-25T09:00:00Z", "hotfix/login"), node(1, "2026-11-24T09:00:00Z")]
        runs = [run(2, "sha2", "2026-11-25T10:00:00Z"), run(1, "sha1", "2026-11-24T10:00:00Z")]
        self.assertEqual({d["id"]: d["is_hotfix"] for d in self.deployments("workflow", prs, runs)},
                         {"run-1": False, "run-2": True})

    def test_merges_mode_does_not_change(self):
        found = self.deployments("merges", [node(1, "2026-11-24T09:00:00Z")],
                                 [run(1, "sha1", "2026-11-26T10:00:00Z")])
        self.assertEqual([(d["id"], d["deployed_at"]) for d in found], [("pr-1", "2026-11-24T09:00:00Z")])


if __name__ == "__main__":
    unittest.main()

"""Self-check for patrol_draft: python3 -I test_patrol_draft.py"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import patrol_draft  # noqa: E402
from patrol_draft import ReviewFailed, checks_green, load_attempts, parse_result, render, verdict_of  # noqa: E402


def open_to_draft(prs, attempts):
    return patrol_draft.open_to_draft(prs, attempts, "2026-12-14")


def pr(number, sha="a", login="dev", draft=False, mergeable="MERGEABLE"):
    return {"number": number, "title": "t", "headRefOid": sha, "author": {"login": login}, "isDraft": draft,
            "mergeable": mergeable}


def attempt(number, sha, result, date="2026-12-14"):
    return {"date": date, "number": number, "sha": sha, "result": result}


prs = [pr(9), pr(2, draft=True), pr(3, mergeable="CONFLICTING"), pr(4, mergeable="UNKNOWN"), pr(5, login="xrompdev"),
       pr(6, login="app/dependabot"), pr(1)]
assert [p["number"] for p in open_to_draft(prs, [])] == [1, 9]
assert [p["number"] for p in open_to_draft([{**pr(1), "author": None}], [])] == [1]  # a deleted account
# One draft per head; a new push is a new head. One paid review that failed is retried, two are not.
for results, expected in ((["started", "drafted"], []), (["skipped"], []), (["started"], [1]),
                          (["started", "started"], []), (["started", "unpaid"], [1]),
                          (["started", "unpaid", "started", "unpaid"], []),
                          (["started", "unpaid", "started"], [1]), (["not started"], [1]),
                          (["not started", "not started"], [])):
    assert [p["number"] for p in open_to_draft([pr(1)], [attempt(1, "a", r) for r in results])] == expected, results
# A usage limit that ate both tries yesterday: today is a new day.
assert open_to_draft([pr(1)], [attempt(1, "a", r, "2026-12-13") for r in ("started", "unpaid") * 2])
assert open_to_draft([pr(1, sha="b")], [attempt(1, "a", "drafted")])
assert open_to_draft([pr(1)], [attempt(11, "a", "drafted")])


def check(status="COMPLETED", conclusion="SUCCESS", name="ci"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion, "startedAt": "T1"}


assert checks_green([check()])
assert not checks_green([]) and not checks_green(None)  # just pushed: no checks yet
assert not checks_green([check(name="review-gate")])  # waits for a review, so it says nothing about CI
assert not checks_green([check("IN_PROGRESS", None)])
assert not checks_green([check(conclusion="FAILURE")])

blocking = {"tier": "Blocking", "rule": "5b Blocking bar", "where": "a.ts:3", "problem": "Lost write.",
            "failure_scenario": "retry -> no row", "source": "patrol", "comment": "This drops {the} write?\n\n```text\nx\n```"}
nit = {**blocking, "tier": "Nit", "failure_scenario": ""}
assert [verdict_of({"concerns": c, "earlier_concerns": []}) for c in ([], [nit], [nit, blocking])] == ["Approve", "Approve with light comments", "Needs review"]

entry = {"number": 7, "head_sha": "f" * 40, "author": "dev", "action": "review", "title": "fix: x", "url": "https://u",
         "risk": {"level": "High: touches money"}}
review = {"summary": "S.", "overview": "O.", "linked_issue": "none", "key_changes": [], "follow_ups": ["later"],
          "earlier_concerns": [{"tier": "Blocking", "url": "https://u#1", "outcome": "fixed", "evidence": "a.ts:9 now checks"}]}
text = render("responsibid-server", entry, {**review, "concerns": [blocking, nit, nit]}, "2026-12-14 23:00")
for expected in ("patrol_verdict: needs review\n", "risk: high\n", "blocking: 1\n", "nits: 2\n", f"head_sha: {'f' * 40}\n",
                 "### 1. Blocking: a.ts:3", "- fixed: Blocking https://u#1 a.ts:9 now checks", blocking["comment"], "/brain:patrol responsibid-server#7"):
    assert expected in text, expected
assert text.count("Failure: ") == 1
assert "No new issues found." in render("r", entry, {**review, "concerns": []}, "now")
# An earlier Blocking concern that still stands is never an Approve, even when the review found nothing new.
for tier, outcome, verdict in (("Blocking", "open", "needs review"), ("Blocking", "disputed", "needs review"),
                               ("Blocking", "fixed", "approve"), ("Blocking", "moot", "approve"), ("Nit", "open", "approve")):
    earlier = [{"tier": tier, "url": "u", "outcome": outcome, "evidence": "e"}]
    text = render("r", entry, {**review, "concerns": [], "earlier_concerns": earlier}, "now")
    assert f"patrol_verdict: {verdict}\n" in text and f"blocking: {int(verdict != 'approve')}\n" in text, (tier, outcome)

good = {"structured_output": review, "num_turns": 3, "total_cost_usd": 0.5}
assert parse_result(json.dumps(good), "", 0) == review
# No review may ever be read out of a failed run: that would save "Approve" for a PR nobody looked at.
for stdout, code in ((json.dumps({**good, "is_error": True, "result": "usage limit"}), 0), (json.dumps(good), 1),
                     (json.dumps({"subtype": "error_max_budget_usd"}), 0), ("", 0), ("[]", 0), ("not json", 0)):
    try:
        parse_result(stdout, "", code)
    except ReviewFailed as error:
        assert error.unpaid is False, stdout
        continue
    raise AssertionError(f"accepted {stdout[:40]!r} with exit {code}")
for cost, unpaid in ((0, True), (0.4, False)):
    try:
        parse_result(json.dumps({"is_error": True, "result": "usage limit", "total_cost_usd": cost}), "", 1)
    except ReviewFailed as error:
        assert error.unpaid is unpaid, cost


# still_wanted: saved only while the PR is open at the reviewed head and I have not acted since the review began.
def wanted_for(state="OPEN", head="a", mine=None, others=None):
    reviews = [{"author": {"login": who}, "submittedAt": at, "state": "COMMENTED"}
               for who, at in (("xrompdev", mine), ("dev", others)) if at]
    patrol_draft.gh_json = lambda *_: {"state": state, "headRefOid": head, "reviews": reviews, "comments": []}
    return patrol_draft.still_wanted(1, "a", "2026-12-14T10:00:00Z")


assert wanted_for() and wanted_for(mine="2026-12-11T10:00:00Z") and wanted_for(others="2026-12-14T10:05:00Z")
assert not wanted_for(state="MERGED") and not wanted_for(head="b") and not wanted_for(mine="2026-12-14T10:05:00Z")


def gh_down(*_):
    raise subprocess.CalledProcessError(1, ["gh", "pr", "view"], stderr="HTTP 502")


patrol_draft.gh_json = gh_down
with contextlib.redirect_stdout(io.StringIO()):
    assert patrol_draft.still_wanted(1, "a", "2026-12-14T10:00:00Z")  # paid for: kept when GitHub can't say

os.environ["TYPESAFE_API_KEY"] = "k"
assert "TYPESAFE_API_KEY" not in patrol_draft.prep_env(dry_run=True)
assert patrol_draft.prep_env(dry_run=False)["TYPESAFE_API_KEY"] == "k"


# Whole polls, with gh, prep and Claude faked.
def run_poll(root, prs, attempts=(), review_error=None, wanted=True, moved=(), dry_run=False):
    """Returns (PRs reviewed, results recorded by this poll, drafts on disk)."""
    home, reviewed = Path(root), []
    (home / "projects/r").mkdir(parents=True, exist_ok=True)
    patrol_draft.STATE_DIR = patrol_draft.DRAFTS_DIR = home
    (home / "r.jsonl").write_text("".join(json.dumps(a) + "\n" for a in attempts))

    def gh_json(*args):
        if args[0] == "repo":
            return {"nameWithOwner": "o/r"}
        return prs if args[1] == "list" else {"statusCheckRollup": [check()]}

    def run_review(_dir, _repo, entry, on_start):
        if review_error and not isinstance(review_error, ReviewFailed):
            raise review_error
        on_start()
        reviewed.append(entry["number"])
        if review_error:
            raise review_error
        return {**review, "concerns": []}

    patrol_draft.Path.home = staticmethod(lambda: home)
    patrol_draft.gh_json, patrol_draft.run_review = gh_json, run_review
    patrol_draft.still_wanted = lambda *_: wanted
    patrol_draft.notify = lambda *_: None
    patrol_draft.prep_one = lambda _dir, n, _dry: {"skipped": [], "to_review": [
        {**entry, "number": n, "head_sha": "moved" if n in moved else "a"}]}
    with contextlib.redirect_stdout(io.StringIO()):
        patrol_draft.poll("r", dry_run)
        recorded = [a["result"] for a in load_attempts(home / "r.jsonl")][len(attempts):]
    return reviewed, recorded, sorted(p.name for p in home.glob("*.md"))


today = time.strftime("%Y-%m-%d")
real_home = patrol_draft.Path.home
many = [pr(n) for n in range(1, 6)]
with tempfile.TemporaryDirectory() as root:  # three per poll, in order
    assert run_poll(root, many) == ([1, 2, 3], ["started", "drafted"] * 3, ["r-1.md", "r-2.md", "r-3.md"])
    (Path(root) / "r-9.md").write_text("---\nblocking: 1\n---")  # closed with a Blocking concern: kept
    assert run_poll(root, [pr(2)], [attempt(2, "a", "drafted")])[2] == ["r-2.md", "r-9.md"]  # 1 and 3 closed
for spent, expected in ((8, [1, 2]), (10, []), (9, [1])):  # ten paid reviews a day; unpaid ones are free
    with tempfile.TemporaryDirectory() as root:
        used = [attempt(90 + i, "z", "started", today) for i in range(spent)]
        free = [attempt(80, "z", r, today) for r in ("started", "unpaid")] * 5
        assert run_poll(root, many, used + free)[0] == expected, spent
for kwargs, expected in (
    ({"dry_run": True}, ([], [], [])),
    ({"moved": (1, 2, 3, 4, 5)}, ([], [], [])),
    ({"wanted": False}, ([1, 2, 3], ["started"] * 3, [])),
    ({"review_error": ReviewFailed("limit", unpaid=True)}, ([1], ["started", "unpaid"], [])),
    ({"review_error": ReviewFailed("bad", unpaid=False)}, ([1], ["started"], [])),
    ({"review_error": subprocess.CalledProcessError(128, ["git", "fetch"], stderr="no network")}, ([], ["not started"] * 3, [])),
):
    with tempfile.TemporaryDirectory() as root:
        assert run_poll(root, many, **kwargs) == expected, (kwargs, run_poll(root, many, **kwargs))
patrol_draft.Path.home = real_home
os.chdir("/")

with tempfile.TemporaryDirectory() as root, contextlib.redirect_stdout(io.StringIO()):
    log = Path(root) / "a.jsonl"
    assert load_attempts(log) == []
    log.write_text('{"number": 1}\n{"numb\n\n{"number": 2}\n')  # a crash cut the second line
    assert [a["number"] for a in load_attempts(log)] == [1, 2]
print("ok")

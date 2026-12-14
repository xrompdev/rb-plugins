"""Self-check for patrol_prep: python3 -I test_patrol_prep.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import subprocess  # noqa: E402

import patrol_prep  # noqa: E402
from patrol_prep import check_status, final_risk, prepare_or_fail, risk_index, thread_outcome, triage  # noqa: E402


import os  # noqa: E402
import tempfile  # noqa: E402

from patrol_prep import record_head  # noqa: E402


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


# record_head: the fetched head's SHA, and force_pushed when my last reviewed commit is no longer an ancestor.
with tempfile.TemporaryDirectory() as repo:
    git("init", "-q", cwd=repo)
    env = ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m"]
    git(*env, "a", cwd=repo); a = git("rev-parse", "HEAD", cwd=repo)
    git(*env, "b", cwd=repo); b = git("rev-parse", "HEAD", cwd=repo)
    git("checkout", "-q", "--orphan", "rebased", cwd=repo)
    git(*env, "c", cwd=repo); c = git("rev-parse", "HEAD", cwd=repo)
    git("update-ref", "refs/patrol/1", b, cwd=repo)
    git("update-ref", "refs/patrol/2", c, cwd=repo)
    cwd = os.getcwd(); os.chdir(repo)
    try:
        e = {"head_ref": "refs/patrol/1", "last_reviewed_commit": a}; record_head(e)
        assert (e["head_sha"], e["force_pushed"]) == (b, False), e
        e = {"head_ref": "refs/patrol/2", "last_reviewed_commit": a}; record_head(e)  # rebased: a not in c's history
        assert (e["head_sha"], e["force_pushed"]) == (c, True), e
        e = {"head_ref": "refs/patrol/1", "last_reviewed_commit": "f" * 40}; record_head(e)  # commit gone locally
        assert e["force_pushed"] is True, e
        e = {"head_ref": "refs/patrol/1", "last_reviewed_commit": None}; record_head(e)  # first review
        assert e["force_pushed"] is False, e
    finally:
        os.chdir(cwd)


def run(name, status, conclusion, started, workflow="CI"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion,
            "startedAt": started, "workflowName": workflow}


rollup = [
    run("build", "COMPLETED", "SUCCESS", "T1"),
    run("lint", "COMPLETED", "FAILURE", "T1"),
    run("gate", "COMPLETED", "SUCCESS", "T2"),  # re-run green after a failure, listed first: newest run wins, not
    run("gate", "COMPLETED", "FAILURE", "T1"),  # the last one in the list
    run("skip", "COMPLETED", "SKIPPED", "T1"),
    run("e2e", "COMPLETED", "SUCCESS", "T1"),  # old green run plus a queued re-run (zero start time): pending
    run("e2e", "QUEUED", None, "0001-01-01T00:00:00Z"),
    run("test", "COMPLETED", "FAILURE", "T1", workflow="A"),  # same name in another workflow does not hide it
    run("test", "COMPLETED", "SUCCESS", "T2", workflow="B"),
    run("review-gate", "QUEUED", None, "T1"),  # waits for a review: never holds approval
    {"__typename": "StatusContext", "context": "qodo", "state": "PENDING", "createdAt": "T1"},
    {"__typename": "StatusContext", "context": "ci/legacy", "state": "ERROR", "createdAt": "T1"},
]
assert check_status(rollup) == {"failing": ["ci/legacy", "lint", "test"], "pending": ["e2e", "qodo"]}, check_status(rollup)
assert check_status(None) == {"failing": [], "pending": []}

FACTS = {"touches_connect": False, "touches_db_schema": False, "environment_ts_changed": False}


def entry(score=None, facts=None, **conditional):
    # Shaped like jev_prepass's output: the index comes from the raw score, the stored score is rounded.
    risk = None if score is None else {"score": round(score, 2), "index": risk_index(score)}
    return {**FACTS, **(facts or {}), "jev": None if score is None else {"risk": risk, "conditional": conditional}}


# Jev alone: its level stands, nothing raised it.
assert final_risk(entry(1.2)) == {"level": "Low", "jev_level": "Low", "raised_by": [], "floor_rules": []}
# Re-rounding the 2-decimal score would give 2.50 -> 2 (Medium); the raw 2.503 is High.
assert final_risk(entry(2.503))["level"] == "High"
# A confident Jev answer on money lifts Low to High; a lower path rule matches but does not raise.
r = final_risk(entry(1.0, {"touches_connect": True}, money=0.9))
assert (r["level"], r["raised_by"]) == ("High", ["money"]), r
assert [m["rule"] for m in r["floor_rules"]] == ["money", "Connect API"], r
# A floor never pulls the level down.
assert final_risk(entry(3.0, {"touches_db_schema": True}))["level"] == "High"
# FLOOR_P is inclusive at 0.8; below it a Jev rule stays a lead, not a minimum.
assert final_risk(entry(0.0, money=0.8))["level"] == "High"
assert final_risk(entry(0.0, money=0.79))["level"] == "Trivial"
# Any migration file is at least Medium; only a destructive one is High.
assert final_risk(entry(0.0, {"touches_db_schema": True}))["level"] == "Medium"
assert final_risk(entry(0.0, {"touches_db_schema": True}, destructive_migration=0.95))["level"] == "High"
# Out-of-range scores clamp: -0.6 rounds to -1, which must be Trivial, not High.
assert final_risk(entry(-0.6))["level"] == "Trivial"
assert final_risk(entry(7))["level"] == "High"
# Without Jev: a path rule gives a minimum only and names it; no rule gives unknown.
r = final_risk(entry(None, {"environment_ts_changed": True}))
assert (r["level"], r["raised_by"]) == ("at least Medium", ["environment.ts"]), r
assert final_risk(entry(None))["level"] == "unknown"
# Jev present but its risk missing: same as without Jev.
assert final_risk({**FACTS, "jev": {"risk": None, "conditional": {}}})["level"] == "unknown"

ME_REVIEW = {"author": {"login": "xrompdev"}, "state": "COMMENTED", "submittedAt": "2026-11-18T10:05:00Z",
             "commit": {"oid": "a" * 40}}
view = {"reviews": [ME_REVIEW], "comments": [], "commits": [{"committedDate": "2026-11-18T10:00:00Z"}]}
# Head unchanged since my review: nothing new.
assert triage({}, {**view, "headRefOid": "a" * 40})[0] == "skip"
# A commit made before my review but pushed after it: the time check misses it, the commit check catches it.
assert triage({}, {**view, "headRefOid": "b" * 40}) == ("re-review", "head moved past the commit I last reviewed")

PR = {"number": 2931, "title": "big", "url": "u", "author": {"login": "dev"}}


def gh_fails(*_):
    raise subprocess.CalledProcessError(
        1, ["gh", "api", "--paginate", "repos/o/r/pulls/2931/files", "--jq", ".[].filename"], stderr="HTTP 404\n")


def odd_response(*_):
    raise KeyError("reviews")


# Any failure in one PR's prep marks only that PR failed, naming the gh call (flags dropped) or the error type.
patrol_prep.prepare = gh_fails
assert prepare_or_fail(PR, "o/r", [], [])["reason"] == "prep failed: gh api repos/o/r/pulls/2931/files: HTTP 404"
patrol_prep.prepare = odd_response
assert prepare_or_fail(PR, "o/r", [], [])["reason"] == "prep failed: KeyError: 'reviews'"

# One bad refspec fails a batched fetch: fall back to one PR at a time and mark only the PR that still fails.
calls = []


def fake_run(cmd, **_):
    refs = [a for a in cmd if a.startswith("pull/")]
    calls.append(refs)
    if any("pull/2/" in r for r in refs):
        raise subprocess.CalledProcessError(128, cmd, stderr="fatal: couldn't find remote ref pull/2/head\n")


patrol_prep.subprocess.run = fake_run
entries = [{"number": n, "head_ref": f"refs/patrol/{n}", "action": "review"} for n in (1, 2, 3)]
patrol_prep.fetch_heads(entries)
assert [e["action"] for e in entries] == ["review", "failed", "review"], entries
assert entries[1]["reason"] == "prep failed: git fetch: fatal: couldn't find remote ref pull/2/head", entries[1]
calls.clear()
patrol_prep.fetch_heads([])
assert calls == [], "no refspec must not run a plain git fetch"


def thread(outdated=False, resolved_by=None, replies=(), total=None):
    who = [("xrompdev", "first"), *replies]
    nodes = [{"author": None if w is None else {"login": w}, "body": b} for w, b in who]
    return {"isOutdated": outdated, "isResolved": resolved_by is not None,
            "resolvedBy": None if resolved_by is None else {"login": resolved_by},
            "comments": {"totalCount": total or len(nodes), "nodes": nodes}}


def outcome(t, author="dev", state="OPEN"):
    return thread_outcome(t, author, state)["outcome"]


# The line changed under the comment: acted on, even if the author also replied.
assert outcome(thread(outdated=True, replies=[("dev", "intended")])) == "fixed"
# Author replied, line unchanged: only the text tells "intended" from "done elsewhere", so it is handed over.
r = thread_outcome(thread(replies=[("dev", "intended"), ("xrompdev", "reword body?"), ("dev", "Reworded it")]), "dev", "MERGED")
assert r == {"outcome": "replied", "author_last_reply": "Reworded it"}, r
# A reply from someone else is not the author's; a deleted author (null) never matches a deleted replier.
assert outcome(thread(replies=[("qodo", "+1")])) == "open"
assert outcome(thread(replies=[(None, "ghost")]), author=None) == "open"
# Resolved: by me means I let it go, by anyone else means accepted.
assert outcome(thread(resolved_by="xrompdev")) == "dropped"
assert outcome(thread(resolved_by="dev")) == "fixed"
# Nothing at all: open while the PR is, unaddressed once it merged or closed.
assert outcome(thread()) == "open"
assert outcome(thread(), state="CLOSED") == "unaddressed"
# More replies than fetched: not judged on part of the thread.
assert outcome(thread(replies=[("dev", "x")], total=150)) == "open"
# I resolved my thread after the author pushed back: still `replied`, and marked as let go.
answered = {**thread(replies=[("dev", "intended")]), "isResolved": True, "resolvedBy": {"login": "xrompdev"}}
assert outcome(answered) == "replied" and patrol_prep.resolved_by_me(answered)
assert not patrol_prep.resolved_by_me({**answered, "resolvedBy": {"login": "dev"}})
assert not patrol_prep.resolved_by_me({**answered, "resolvedBy": None}) and not patrol_prep.resolved_by_me(thread())
import http.client  # noqa: E402
import io  # noqa: E402
import urllib.error  # noqa: E402

from patrol_prep import check_anchors, hunk_lines, jev_failure, note_frontmatter, settle_note  # noqa: E402


def http_error(code, body):
    return urllib.error.HTTPError("https://api", code, "Payment Required", {}, io.BytesIO(body))


# A Jev failure names the status and the service's message, whatever shape the body has.
assert jev_failure(http_error(402, b'{"detail":{"error_type":"billing_error","message":"no credits"}}')) == "HTTP 402: no credits"
assert jev_failure(http_error(401, b'{"detail":"bad key"}')) == "HTTP 401: bad key"
for body in (b"<html>", b"", b"[1]", b'{"detail":null}'):
    assert jev_failure(http_error(402, body)) == "HTTP 402: Payment Required", body
class CutOff:
    def read(self, *_):
        raise http.client.IncompleteRead(b'')

    def close(self):
        pass


assert jev_failure(urllib.error.HTTPError('u', 503, 'Down', {}, CutOff())) == 'HTTP 503: Down'
assert jev_failure(TimeoutError("timed out")) == "TimeoutError: timed out"

# I commented without a review, then the author force-pushed: only the timeline shows it.
patrol_prep.gh = lambda *_: "2026-11-18T09:00:00Z\n2026-11-18T11:00:00Z\n"
assert patrol_prep.force_pushed_after("o/r", 1, "2026-11-18T10:05:00Z")
assert not patrol_prep.force_pushed_after("o/r", 1, "2026-11-18T11:00:00Z")
patrol_prep.gh = lambda *_: ""
assert not patrol_prep.force_pushed_after("o/r", 1, "2026-11-18T10:05:00Z")

PATCH = "@@ -1,3 +1,4 @@\n ctx\n-old\n+new\n+added\n ctx\n\\ No newline at end of file\n@@ -20 +30,2 @@ def f():\n+x\n+y"
assert hunk_lines(PATCH) == {1, 2, 3, 4, 30, 31}, hunk_lines(PATCH)
assert hunk_lines(None) == set()
assert hunk_lines('@@ -1 +1,2 @@\n+a\x0cb\u2028c\n+d\n') == {1, 2}  # only a newline ends a line
checked = check_anchors(["a.ts:3", "a.ts:5", "a.ts:28", "dir/b:c.ts:1", "big.bin:9", "gone.ts:1"],
                        {"a.ts": PATCH, "dir/b:c.ts": "@@ -0,0 +1 @@\n+x", "big.bin": None}, head_moved=False)
assert [c["ok"] for c in checked] == [True, False, False, True, None, False], checked
# Exactly one past a hunk's last line is refused; the nearest accepted line is offered (the lower one on a tie).
assert (checked[1]["nearest"], checked[2]["nearest"], checked[5]["nearest"]) == (4, 30, None), checked
assert check_anchors(["a.ts:17"], {"a.ts": "@@ -1 +10 @@\n+x\n@@ -20 +24 @@\n+y"}, False)[0]["nearest"] == 10
assert [c["ok"] for c in check_anchors(["a.ts:3"], {"a.ts": PATCH}, head_moved=True)] == [None]

U = "https://github.com/o/r/pull/7#discussion_r"
NOTE = "\n".join([
    "---", "type: review", "pr: 7", "repo: o/r", "---", "## Review",
    f"- [ ] Blocking: lost write a.ts:3 [rule:: 5c Failure and retry] [call:: posted] [url:: {U}1] [outcome:: open]",
    f"- [ ] Nit: cast b.ts:9 [call:: posted] [url:: {U}2] [outcome:: open]",
    f"- [ ] Nit: mine c.ts:1 [call:: edited] [url:: {U}3] [outcome:: disputed]",
    "- [ ] Nit: gate [call:: posted] [url:: https://github.com/o/r/pull/7#issuecomment-9] [outcome:: open]",
    "- [ ] Nit: dropped draft [call:: ignored] [url:: none] [outcome:: open]",
    f"- [ ] Nit: cut off d.ts:2 [call:: posted] [url:: {U}5]",
    f"- [x] Nit: old e.ts:1 [call:: posted] [url:: {U}6] [outcome:: fixed] [settled:: 2026-11-01]",
])
assert note_frontmatter(NOTE) == {"type": "review", "pr": "7", "repo": "o/r"}
assert note_frontmatter("no frontmatter") == {}
threads = [{"url": U + "1", "outcome": "fixed"}, {"url": U + "2", "outcome": "replied", "author_last_reply": "intended"},
           {"url": U + "3", "outcome": "unaddressed"}, {"url": U + "6", "outcome": "unaddressed"}]
# Open PR: the fixed thread is written and ticked, the reply is handed back, nothing is settled.
text, written, replied = settle_note(NOTE, {"state": "OPEN", "comments": threads}, "2026-12-12")
lines = text.split("\n")
assert lines[6].startswith("- [x] Blocking") and "[outcome:: fixed]" in lines[6], lines[6]
assert written == [{"concern": "Blocking: lost write a.ts:3", "outcome": "fixed"}], written
assert [(r["concern"], r["author_last_reply"]) for r in replied] == [("Nit: cast b.ts:9", "intended")], replied
assert lines[7:] == NOTE.split("\n")[7:] and "settled" not in "".join(lines[:12])
# Merged: every line is settled except the reply still to be read; an outcome already judged is not downgraded,
# a conversation comment keeps its outcome, and a line with no outcome field is read as open.
text, written, replied = settle_note(NOTE, {"state": "MERGED", "comments": threads}, "2026-12-12")
lines = text.split("\n")
assert "[settled:: 2026-12-12]" in lines[6] and "settled" not in lines[7] and len(replied) == 1
assert "[outcome:: disputed] [settled:: 2026-12-12]" in lines[8], lines[8]
assert lines[9].endswith("[outcome:: open] [settled:: 2026-12-12]") and lines[10].endswith("[settled:: 2026-12-12]")
assert lines[11].endswith(f"[url:: {U}5] [settled:: 2026-12-12]") and lines[12] == NOTE.split("\n")[12]
# A cut thread list: the inline concern whose thread was not fetched waits for the next run.
text, _, _ = settle_note(NOTE, {"state": "MERGED", "comments": threads, "threads_truncated": True}, "2026-12-12")
assert "settled" not in text.split("\n")[11] and "settled" in text.split("\n")[9]
# What each thread outcome may overwrite, one line at a time.
for new, current, expected in (("fixed", "open", "fixed"), ("fixed", "disputed", "fixed"), ("fixed", "moot", "moot"),
                               ("dropped", "open", "dropped"), ("dropped", "disputed", "disputed"),
                               ("unaddressed", "open", "unaddressed"), ("unaddressed", "fixed", "fixed"),
                               ("replied", "disputed", "disputed")):
    line = f"- [ ] Nit: x a.ts:1 [call:: posted] [url:: {U}1] [outcome:: {current}]"
    text, _, replied = settle_note(line, {"state": "OPEN", "comments": [{"url": U + "1", "outcome": new}]}, "2026-12-12")
    assert f"[outcome:: {expected}]" in text and not replied, (new, current, text)
# Running it again changes nothing.
# The reviewed SHA is an argument: refs/patrol/<n> can be moved by another patrol, and then the gate and the anchor
# check would compare the new head with itself.
patrol_prep.gh_json = lambda *a: ({"headRefOid": "b" * 40} if a[0] == "pr" else
                                  [[{"filename": "a.ts", "patch": "@@ -0,0 +1 @@\n+x"},
                                    {"filename": "moved.ts", "changes": 0}, {"filename": "big.bin", "changes": 9}]])
where = ["a.ts:1", "moved.ts:1", "big.bin:1"]
assert [r["ok"] for r in patrol_prep.check_lines("o/r", 1, "b" * 40, where)["results"]] == [True, False, None]
assert [r["ok"] for r in patrol_prep.check_lines("o/r", 1, "a" * 40, where)["results"]] == [None, None, None]
once = settle_note(NOTE, {"state": "MERGED", "comments": threads}, "2026-12-12")[0]
assert settle_note(once, {"state": "MERGED", "comments": threads}, "2026-12-13")[0] == once
print("ok")

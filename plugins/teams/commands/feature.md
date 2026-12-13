---
description: Start a feature team — server-dev and client-dev, plus php-legacy when legacy behaviour is involved
argument-hint: "<issue number, URL or feature description>"
---

# Feature team

Build the feature in `$ARGUMENTS` with an agent team. You are the **lead**: you own the task list and the final summary; teammates own the code in their repo.

## 1. Scope

1. Read the issue or description. If it is a GitHub issue, fetch it with `gh issue view`.
2. Locate the repos the feature touches (`responsibid-server`, `responsibid-client-v2`, `responsibid-php`) under the working directory or `~/projects`. Ask the user for any path you cannot find.
3. Decide whether legacy PHP behaviour is involved (a port, or PHP code that reads or writes the same data). Include `php-legacy` only then.
4. Write the task list: one task per teammate, each ending on that teammate's completion criterion. Put the legacy inventory and the contract agreement first; implementation tasks depend on them.

## 2. Spawn

Before spawning, read the Preflight table in `~/obsidian/responsibid-brain/Areas/ResponsiBid/services/teams/blockers-log.md` and run each check that matches the repos this team touches. Fix or report a failure first, and put the known fixes for a teammate's repo in its brief.

Create the team with one teammate per role, using the plugin's agent types: `server-dev`, `client-dev`, and `php-legacy` when included. Give each teammate its repo path, the base branch, the feature branch name, and the issue text. The brief also names the command for every CI test target of that repo (e2e and schema checks included) and who runs any target the teammate can't, and says that a commit with no passing test run is not done.

Before you spawn, write a handoff to `~/obsidian/responsibid-brain/Areas/ResponsiBid/services/teams/handoffs/<issue number or short feature name>-feature-handoff.md`: tasks, branches, the contract and user decisions under a version line, open questions, and the last green test list. If that folder already has a handoff for the same issue or feature, read it and continue from it. Update it at each task change, because a restart gives no warning and wipes `/tmp`. Put its path in every brief, and tell each teammate to re-read it and quote its version line before asking you a question or sending a report.

Each teammate works in its own repo, so their edits never share a file.

Also spawn `retro-observer`, team `feature`, with the issue and the task list.

**Agent performance:** send `retro-observer` each event as it happens, stamped in UTC by running `date -u` when you send it and never estimated (task assigned, blocked, unblocked, contract round, report sent back against its criterion, done). When the user asks how the agents are doing, ask `retro-observer` for its snapshot and show it unchanged. Apply a tuning change only after the user approves it.

## 3. Run

- Hold implementation until `server-dev` and `client-dev` have both confirmed the contract.
- Write the confirmed contract, and each later contract change or user decision, into the handoff and bump its version line before you message it. A busy teammate reads messages only after its turn ends, so count a decision as received when the teammate quotes the new version.
- When a teammate reports done, check its report against its task's completion criterion before marking the task complete.

## Done

The team is done when every task is complete and you have given the user: the agreed contract, per-repo changes with the commands run and their results, every item a teammate could not check, and the path of `retro-observer`'s retro. Wait for the retro before you shut the team down.

# OpenSpec Console: design for review

Draft of 2026-12-22. Nothing here is built yet. The plan is in three OpenSpec changes in `graph-store`:

| Store | Change | Covers |
|---|---|---|
| `graph-store` | `add-repo-location` | where each registered repo's code is |
| `ui` | `add-agent-console` | the Console page with the agent chat |
| `ui` | `add-console-actions` | permissions, buttons, decisions; removes the review console |

**How to review:** search for `[REPLY]` and write your answer on the `Answer:` line. Each question has my proposal, so "ok" is enough. After your answers I will update the two changes.

## 1. Vision

One page, **Console**, to develop a repo with the OpenSpec workflow and Claude Code, the way the terminal works today, with the documents in view. You choose what to do next: no step is forced. The one thing that blocks is the agent itself, when it needs a decision from you (section 6).

Today's two pages become one:

- **Roadmap** (read-only view) becomes the body of the Console.
- **Review console** (five mandatory gates) is removed.

## 2. Workflow

| Step | In the Console | Sends to the agent |
|---|---|---|
| Select a repo | repo picker (only repos registered with `graph-store`) | |
| Brainstorm | **Explore** | `/openspec-explore` |
| Keep the brainstorm | **Save exploration** | create the change, write `explore.md` |
| Draft | **New change** | `/openspec-propose` |
| Review proposal and design | read the tabs, **Request change** | `/openspec-update-change` |
| Implement, work with the agent | **Apply**, then chat | `/openspec-apply-change` |
| Verify | outside the Console | |
| Decide what the agent asks | answer in the chat or in **Decisions** | your answer |
| Approve (optional) | **Approve** | nothing: writes to `decisions.yaml` |
| Archive | **Archive** | `/openspec-archive-change` |

Buttons are shortcuts. Each sends a message you can see in the chat, and you can always type instead.

## 3. Layout

The Roadmap layout stays; the chat joins the sidebar.

```text
+----------------------+------------------+----------------------------------+
| SIDEBAR              | LIST (20%)       | DETAIL (80%)                     |
|                      |                  |                                  |
| Console              | * add-foo        | add-foo                          |
| Repo [ app-graph v ] |   add-bar        | [explore][proposal][design]      |
| Refresh   Snapshot   |   add-baz        | [tasks][specs/...]               |
| Milestones           |                  |                                  |
| Specs                |                  |  (document)                      |
| Changes              |                  | [Request change]  [Approve]      |
| Decisions (2)        |                  |                                  |
|----------------------|                  |                                  |
| add-foo  | design    |                  |                                  |
| you: ...             |                  |                                  |
| agent: ...           |                  |                                  |
| Run `pytest`?        |                  |                                  |
| [Once][Session][Deny]|                  |                                  |
| [ type a message   ] |                  |                                  |
| [Apply] [Explore]    |                  |                                  |
+----------------------+------------------+----------------------------------+
```

- The URL keeps naming the repo, view and entry, so it can be bookmarked.
- After each agent turn the lists, documents and task counts refresh from the files.
- **Stop** ends a running turn.
- **Request change** and **Approve** are links above the document, so a long one does not hide them.
- There is no Commit button, so the Console never handles git credentials. You can still ask the agent to commit or push; it uses your machine's git setup, under your permission settings.

[REPLY] Q1. The sidebar is narrow for a long agent conversation with code blocks. You can drag it wider. Is that acceptable?
Proposed: yes for the first version. The alternative is a third column, which squeezes the documents.
Answer: yes

[WEN] place "[Request change] [Approve]" two links above the displayed doc, because the doc could be very long, user may not see  them

## 4. The chat follows the phase

The chat shows the selected change and its phase, tells the agent both with each message, and puts the fitting button first. All buttons stay available.

| Phase | When | First button |
|---|---|---|
| explore | no change selected, or only `explore.md` | Explore |
| design | planning documents exist, no task done, Apply not sent | Request change, Apply |
| build | Apply sent or some tasks done, tasks remain | Apply |
| archive | all tasks done, or archived | Archive |

The phase is worked out from the files and the log each time; it is never stored.

[REPLY] Q2. `work-graph`'s `sdd` pack has six stages: explore, plan, design, build, verify, archive. Should the chat use these four, or all six?
Proposed: four. Plan and design are reviewed together here, and verify happens outside the Console.
Answer: ok. current Console is to work with and support OpenSpec, `work-graph`'s `sdd` pack is more generic.

[REPLY] Q3. One conversation per repo, or one per change?
Proposed: one per repo, as in a terminal session, so what you said while exploring carries into the change. A "New conversation" button starts a clean one.
Answer: ok

## 5. Agent

```text
Streamlit page --HTTP--> FastAPI engine --> runner --> Claude Code
 (display only)          (turns, log,       cli | sdk    cwd: code folder
                          phase, prompts)                also: store folder
```

- **Two runners**, chosen by `OPENSPEC_UI_RUNNER=cli|sdk`. `cli` (`claude -p`) is the default and needs nothing new. The Agent SDK is an optional install. No planned feature requires it.
- **Permissions:** whatever your Claude Code settings already allow runs without asking. Anything else is shown in the chat: Allow once, Allow for this session, Deny. With `claude -p` this uses `--permission-prompt-tool` and a small local helper.
- **Questions** from the agent appear in the chat with their options.
- **Your skills, `CLAUDE.md` and settings** apply as in the terminal.
- **Billing:** your Claude subscription. API-key variables are removed from the agent's environment.
- **Where it works:** directly in your checkout, not in a per-run worktree. Git is the undo.
- **Local only:** the engine accepts requests from this machine only.

To be verified first (the first tasks): subscription billing, permission prompts, agent questions, skill commands and the second folder, with `claude -p` and then the SDK.

[REPLY] Q4. The Console makes no commits of its own; you ask the agent to commit and push, as you do now. Do you want a **Commit** button?
Proposed: not in the first version.
Answer: no commit button, user should do git operations outside UI

[REPLY] Q5. **Request change** asks the agent to revise a document. Do you also want to edit a document by hand in the page?
Proposed: no. Use VS Code; the page shows the result.
Answer: ok

[REPLY] Q6. Should two repos be able to run agent turns at the same time?
Proposed: yes, one turn at a time per repo.
Answer: ok

## 6. Decisions and the log

Flexible gates: **you** are never made to approve anything, and **the agent** waits only when it has asked you something.

| What | Where | Blocks anything? |
|---|---|---|
| A decision the agent asks for | `openspec/decisions.yaml` | yes: the agent waits for your answer |
| An approval you choose to give | `openspec/decisions.yaml` | no |
| Messages, agent actions, permission answers | database (passive log) | no |

The database is SQLite at `~/openspec/data/openspec-ui/openspec-ui.sqlite3` by default, the same file whatever folder you start from. `OPENSPEC_UI_DATABASE_URL` changes it. Claude Code's own transcripts under `~/.claude/projects/` are separate.

```yaml
# <store>/openspec/decisions.yaml (beside milestones.yaml; no file means no decisions)
decisions:
  - id: d1
    change: add-foo
    stage: design              # explore | proposal | design | specs | tasks | build
    asked_by: agent
    question: Store sessions in SQLite or in files?
    options: [SQLite, files]
    status: pending            # pending | approved | changes-requested | answered
  - id: d2
    change: add-foo
    stage: proposal
    asked_by: human
    status: approved
    by: wen
    at: 2026-12-22T15:04:00Z
    files:
      proposal.md: 3f9a1c      # fingerprint of what was approved
    comment: keep the API small
```

- **Approve** sits above each document: proposal, design, tasks and every spec delta. One document per approval; there is no approval of a whole change.
- A pending entry is filled in once. A resolved entry is never changed; a new decision is a new entry.
- If an approved document changes later, the page says "changed since approval".
- A pending decision survives closing the page or restarting the engine. Answering it continues the conversation.
- Permission prompts (Allow or Deny) stay in the log only. They are too frequent for this file.
- One limit: the agent can write files, so "only a human resolves a decision" is a rule it is told, not a lock. Git history shows who changed the file.

**Decisions view:** a fourth view beside Milestones, Specs and Changes. Pending entries come first, and the sidebar link shows how many are waiting. Picking one shows the question, options, an answer box and a link to the change.

[REPLY] Q7. Answered by your `decisions.yaml` suggestion: approve a single document or the whole change. Anything to add to the entry's fields?
Proposed: no.
Answer: no blanket approval, one must go thru each entry

[REPLY] Q12. In your terminal, without the Console, should the agent follow the same convention (write a pending entry and stop)? That needs a few lines in your `CLAUDE.md` or the `graph-store` skill.
Proposed: yes, later, in the `graph-store` skill. The Console tells its own agent from the start.
Answer: ok

## 7. Repos and folders

A store id says where the specs are, not where the code is. `graph-store register` will record that.

```text
graph-store register <folder>   -> records the folder
graph-store register <url>      -> clones into OPENSPEC_UI_WORKTREE_DIR, records the clone
```

- `OPENSPEC_UI_WORKTREE_DIR` defaults to `~/openspec/worktree`.
- Locations are kept in `repo.locations.yaml` in the `graph-store` checkout, ignored by git, because paths differ per machine and the shared registry is published.
- A repo with no recorded location can be browsed; its chat is disabled and shows the command to run.

[REPLY] Q8. Your repos are already registered, so each needs `graph-store register <folder>` once more to record its location. Is that fine, or should a command find them under a folder such as `~/projects/digital-duck`?
Proposed: register each once. There are about ten.
Answer: user must register a repo to graph-store to be covered by UI, no search

## 8. What is removed

- The review console page, runs, the five mandatory gates, per-run worktrees and engine-run tests (ask the agent to run tests).
- Specs `checkpoint-gates`, `review-api` and `review-console` are retired; `agent-runner` and `audit-trail` are rewritten.
- Old database tables are left in place, unused.
- The `ui` store's `openspec/config.yaml` says the product's value is mandatory checkpoints. It will be rewritten.

[REPLY] Q9. Is it right to remove the gated flow completely, with no "strict mode" to switch it back on?
Proposed: yes. It remains in git history.
Answer: yes

## 9. Out of scope

Verifying results in the page; registering repos from the page; agents other than Claude Code; multi-user or remote access; exports for project managers. Sharing this tool with others would need a check of the terms for subscription sign-in.

## 10. Build order

1. `add-repo-location` (`graph-store`).
2. `add-agent-console` (`ui`): verify the runners, then the chat with permission prompts and agent questions.
3. `add-console-actions` (`ui`): buttons, decisions, and last remove the review console.

The prompts moved into step 2 after its spike: without them the agent's file writes and `openspec` commands are refused.

Later, not yet planned: **reports and export** (how a repo was built with OpenSpec, linking to its `graph-store` folder) and analytics on time and tokens. **The report must show time and tokens spent**, per change and per phase. The log records each turn's duration, tokens, change and phase from the start, so there is data when we get there.

Work done in a terminal is not in the Console's log. Claude Code's transcripts hold token counts, but by default they are deleted after 30 days (`cleanupPeriodDays`), so raise that setting now if you want the history.

[REPLY] Q10. `add-agent-console` is large. Split it into (a) chat with the agent and (b) permissions, buttons and decisions, so you can try it sooner?
Proposed: split. You get a chat that can explore within the first one; the old console is removed in the second.
Answer: ok

[REPLY] Q13. For Q4 I took "git operations outside UI" to cover the agent too: it may read status and diffs but not commit or push, even if you ask in the chat. Is that what you meant, or only no Commit button?
Proposed: the agent does not commit or push.
Answer: only no Commit button, because one may have to deal with GITHUB_TOKEN (answered in chat)

## 11. Anything missing?

[REPLY] Q11. What else should the Console do that this document does not cover?
Answer: we should have report and export features, e.g. One can see how a repo was built using openspec, with URL links to graph-store repo. maybe later to do analytics on benefits of adopting OpenSpec in time/token savings. 


## 12. Benefits of OpenSpec

[WEN] I like openspec to introduce structure into AI coding. It aligns well with my software development practice, e.g. I have develop SPL - Structured Prompt Language to design agentic workflow
- https://arxiv.org/abs/2607.07727
- https://arxiv.org/abs/2602.21257

It is also a great learning experience to see how AI coding agent works

[AI] Why OpenSpec, or spec-driven development (SDD) in general, helps an AI coding agent. This is my view from how it works and from building this project; none of it is a measurement.

- **Intent outlives the conversation.** An agent forgets between sessions, and long sessions get summarized. Proposal, design, specs and tasks are on disk, so a new session, or a different agent, starts from the same agreement.
- **Mistakes are cheaper to fix in a plan.** This Console was re-planned several times (clone folder, one change split into two, blanket approval dropped). Each was an edit to text, with no code to undo.
- **"Done" is defined before the code.** Follow BDD engineering principle, each requirement has WHEN/THEN scenarios the agent can turn into tests, and you can   check the result against them instead of against its own summary.
- **Scope is explicit.** "Out of scope" and a task list limit the common failure of doing more, or quietly less, than asked.
- **Context is selective.** The agent reads the specs that matter instead of inferring behaviour from the whole codebase.
- **Review moves to where you add most.** Reading a page of requirements is faster than reading a large diff to work out what was intended.
- **History explains why.** Archived changes and `decisions.yaml` record what was chosen, which `git log` alone often does not.

**An example: What the batch-apply work showed** (the changes `batch-apply-changes`, `order-batch-apply-by-dependency` and `limit-parallel-turns`, all 2026-12-23). Again my observation from building them, not a measurement.

- **The design settled the risky choices before any code.** Where the queue lives (in the engine, not the page, so a closed tab cannot lose or double-send it), a fresh conversation per change, and stop-on-failure were each written down with the rejected alternative. Nobody had to rediscover them during the build or reverse them afterwards.
- **A small follow-up stayed small.** Ordering by prerequisites came as its own change, a day later, because the first change had a "Non-Goals" list that named it. The scope held and the second change was cheap to write.
- **Each change cut a different way.** `limit-parallel-turns` began as an exploration (`explore.md`) and became a change only after the questions were answered. Thinking first and committing later is the part that spares rework.
- **The artifacts expose gaps.** Writing "Risks" forced the unpleasant case into the open: a queue without Accept All stalls on its first prompt. We chose to warn about it, not block it, and the choice is on record.
- **Specs carry an unglamorous rule across sessions.** "One turn per repo, and per code folder" and "state is in engine memory, lost on restart" are stated once. A later session reading them does not need the earlier conversation.
- **Limit seen:** the prerequisite is a prose line in `tasks.md`, which the engine parses. A differently worded dependency is invisible. A convention in prose works only as long as people keep to it, and `openspec validate` cannot check it.

**From my experience** (Wen): planning and book-keeping do cost more tokens, but without OpenSpec artifacts the agent spends tokens on re-discovery instead, and on a large code base I have seen Claude struggle and fail at maintenance and refactoring.

So the comparison to make is not "with specs costs more up front", but the total for a change: planning, discovery, building and rework, and whether it succeeded at all.

**Limits**

- It costs time and tokens up front. For a typo or a one-line fix it is overhead.
- `openspec validate` checks that documents are well formed, not that they are right or that the code follows them. Tests and your review still do that.
- Specs go stale if changes are not archived, and a stale spec misleads an agent more than none.

**Connection to SPL** (from the two abstracts only). SPL states what a workflow should do declaratively, and [2607.07727](https://arxiv.org/abs/2607.07727) pairs probabilistic model steps with deterministic checks. SDD does something similar one level up: a written intent, a probabilistic agent, and checks on what it produces. SDD's checks are weaker, since scenarios are prose until turned into tests. The results in those papers are about SPL and say nothing about OpenSpec.

**Testing the claim.** The log records duration and tokens per turn. To show savings we would also need a comparison, for example similar changes built with and without specs, counting tokens, your time, rework turns and defects found later.

## 13. How AI agent works

[WEN] This is more or less how an engineer should work to build something. That is SDD in general. OpenSpec in particular externalizes the process and the artifacts, so that both the human and the agent can agree on them.

[AI] My answer to the question "given a complex prompt to build a production-ready app, how would you manage all the pieces?" This is how I would work, not a measurement. I plan first, but a to-do list is only part of it: it tracks what is left, not whether what is done is right or is what was meant.

1. **Settle what only the human can decide:** who uses it, what data it holds, where it runs, what is out of scope. A wrong guess here is the most expensive mistake.
2. **Write it down on disk:** the design, then a series of small changes, each with scenarios and tasks. Long sessions get summarized and details drop out.
3. **Build one thin path end to end first,** so integration problems show up early.
4. **Verify each step** with tests, then by running the real app, before starting the next.
5. **Stop for approval** where a mistake is hard to undo: data migrations, deployment, anything touching secrets.

**A weak spot seen while building this Console:** tests passed while the running app still crashed, because it held older code. "All tasks ticked" does not mean it works.

**"Production ready"** also needs things nobody remembers to put in a prompt, such as backups, logging, access control and a way to roll back. State them as requirements at the start.

So rather than building from one big prompt, turn the prompt into a roadmap the human can correct, then take one change at a time. That is essentially the OpenSpec loop: the plan and its artifacts live outside the conversation, where both sides can read, correct and agree on them.

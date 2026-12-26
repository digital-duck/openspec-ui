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

## 14. Operating reference

Moved from the README. This is how the Console behaves today; sections 1 to 13 above are the design it came from.

### Store command and checkouts

The Console runs one external command to list repos and write roadmaps. The default is `openspec-store`, a dependency of the Console. Two variables choose another command or the checkouts it reads, with no code change. `graph-store` still works while it is installed:

```bash
export OPENSPEC_UI_STORE_COMMAND=graph-store             # which command (omit it for the default, openspec-store)
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store      # which checkout of repo stores it reads
```

Stores can live in more than one checkout (for example the private `graph-store` and the public `openspec-store`, since `openspec-store publish` moves a store between them). Name them all, separated by `:`, and the Console reads each and lists every repo once, with the code folder recorded in the checkout that holds its store:

```bash
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
```

Set `OPENSPEC_UI_STORE_DIR` when you switch. Without it a command finds the checkout holding **its own** store, and the repos whose stores live in another checkout are listed with no code folder, so their chat is off. The **Settings** page shows the command, its version and the checkout in force. Unsetting both variables goes back to `graph-store`.

### Store and repo

With repos in more than one checkout (see above), the Console sidebar has a **Store** dropdown above **Repo**; the Repo list shows only the picked store's repos, and a new store selects its first repo. A store is named by its checkout folder (`graph-store`, `openspec-store`). With one checkout there is no Store dropdown.

Addresses may carry the store: `?store=openspec-store&repo=zinet&view=specs&item=...`. A link without `store` (every bookmark from before) still works, because the repo says which store it is in; if a link names a store that does not hold the repo, the repo is shown in its own store with a note.

### Regression run against the real tool

`zinet` is the public store used to check the Console against the real tool and checkouts. The run only reads (no roadmap refresh, no chat message, no agent):

```bash
export OPENSPEC_UI_STORE_COMMAND=openspec-store
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
OPENSPEC_UI_REGRESSION=1 pytest -m regression
```

Without `OPENSPEC_UI_REGRESSION=1` these tests are skipped; with it, a missing tool or `zinet` store fails with what to install or register.

### Limits on running turns

- **At most `OPENSPEC_UI_MAX_TURNS` turns run at once** (default 3), counted across repos. A turn waiting for your answer, and a batch of changes being applied, each hold one slot. A further message is refused, not queued: nothing is started or logged, and the message names the busy repos and which of them are waiting for an answer. A slot frees when a turn ends, fails or is stopped.
- **One turn per code folder.** A turn is refused while another runs in the same folder under any repo name, or in a folder that contains it or lies inside it (links are followed).

Not covered: terminal `claude` sessions, a second engine on the same database, edits to the same files by hand, commits to `graph-store`, and concurrent roadmap writes. The limits live in the engine's memory, so a restart clears them.

### Settings page

The **Settings** page (the third page, in the sidebar) shows how the next turn will run and lets you change it without restarting the engine:

- **In force:** for the runner, model, effort and the number of turns at once, the value the next turn uses and where it comes from: *your choice on this page*, *the engine's environment* (for the model, `ANTHROPIC_MODEL`; for the runner and the limit, the variables above) or *the default*. A model or effort that is not chosen is passed as no option, so Claude Code decides. The page also shows whether Claude Code is signed in.
- **Choose:** the runner (`claude -p` or the Agent SDK), the model (`opus`, `sonnet`, `haiku`, `fable`, plus any under `models:` in the settings file), the effort (`low`, `medium`, `high`, `xhigh`, `max`) and the limit on running turns (1 to 10). *Default* removes your choice. A choice applies from the next turn, for all repos; a running turn keeps what it started with, and lowering the limit below what is running stops nothing. Choosing the Agent SDK when it is not installed is refused and says what to install.
- **Coding agents:** Claude Code, Codex CLI and Gemini CLI, whether each is on the engine's `PATH` and its version. Only Claude Code can be picked; the others are marked *not supported yet*.
- **Settings file:** your choices are kept in `~/openspec/openspec-ui.settings.yaml` (change the place with `OPENSPEC_UI_SETTINGS_FILE`), outside git. You may edit it:

  ```yaml
  runner: cli          # cli | sdk
  model: opus
  effort: high
  max_turns: 4         # 1 to 10
  models: [claude-opus-4-1]   # more model names to offer
  ```

  A file that is not valid, or holds a value the page does not offer, is shown on the page and left as it is; no turn starts until you fix it. The page and its routes accept only these values: no program paths, addresses or keys, and nothing that changes permission requests.

Each finished turn records the model the agent reported, and the Chat Log shows it in the turn's header. A turn recorded before this, or for which the agent reported none, shows no model. A conversation can go on after a change of model or runner, because both runners resume Claude Code's own session.

The database holds your messages, the agent's replies and the commands and file contents it asked to use. Keep it private and out of git.

### Database

```bash
openspec-console migrate   # create or update the schema at OPENSPEC_UI_DATABASE_URL (`alembic upgrade head` from a clone does the same)
```

All persistence goes through `openspec_ui.db.repository`; models use only portable types (UUID keys, UTC timestamps, JSON columns), so an enterprise database is a URL change.

**Several tabs or instances on one file.** Every SQLite connection waits up to 30 seconds for a lock, and a database kept in a file runs in write-ahead logging (WAL), so a reader is not held up by a writer. Only `db/session.py` sends these SQLite statements (`tests/test_portability.py` allows `PRAGMA` there and nowhere else); another database, or SQLite in memory, gets none of them. Two instances (each with its own `serve` and `ui` ports) may share one database file. They share one set of records: conversations, the Chat Log and decisions are keyed by repo id, so two instances on the same repo show the same conversation. For separate histories give each its own `OPENSPEC_UI_DATABASE_URL`.

While the database is open, SQLite keeps `<name>-wal` and `<name>-shm` beside it. They are normal and go away on a clean close. To copy or back up the database, stop the Console, or copy all three files. Keep the folder on a local disk: on a network or synced folder SQLite cannot use WAL and keeps its old mode (the Console still works, with the 30-second wait). A file made before this change is switched on first use, and an older Console can still open it.

### Console views and chat

One page for a repo that uses OpenSpec: milestone progress, specs, changes and their documents, with a chat with Claude Code in the sidebar. It needs the `openspec` and `claude` CLIs, signed in, and a current `openspec-store` (a dependency, see the README's Quick start), all on the machine where the engine runs:

```bash
pip install openspec-console                          # brings openspec-store, the command the Console runs
openspec-store register ~/openspec/openspec-ui           # once per repo: a folder, or a git URL to clone
openspec-console migrate                              # once, and after schema updates
openspec-console serve                                     # in one terminal
openspec-console ui                                        # in another, then open http://127.0.0.1:8501 (--port to change)
```

Only repos registered with `openspec-store` can be picked. One with no code folder recorded (`openspec-store locations` shows which) can be browsed, but its chat is off.

- **Repo** picks a registered repo. The button beside the label reloads the list of repos; the one beside the dropdown refreshes the picked repo's roadmap.
- The **View** dropdown offers three views: **Milestones** (with unplanned changes), **Specs** and **Changes**. The last two list each entry with its state and show the picked one's `.md` documents, a change's proposal, design and tasks in tabs. Entries are links and the address records repo, view and entry, so it can be bookmarked (`/?repo=ui&view=changes&item=add-roadmap-page`).
- The roadmap refresh button writes `openspec/roadmap.graph.yaml` in the OpenSpec root that holds the repo's specs; opening the page only reads.
- **Snapshot** (at the bottom of the sidebar) also keeps a dated, named copy in `openspec/roadmaps/`, never overwritten.
- Milestones come from `openspec/milestones.yaml`, which you write:

  ```yaml
  milestones:
    - id: mvp-1
      goal: A human can review every agent checkpoint
      must: [add-checkpoint-engine, {change: add-review-console, size: M}]
      optional: [{change: add-graph-view, size: L}]
  ```

  A `must` item counts as done only when its change is archived.
- Nothing is committed for you, and nothing about a roadmap is stored in the database.

#### The chat

- The agent works **in your own checkout**, not a copy (a repo cloned from a URL is different, see [Worktrees](#worktrees-for-repos-cloned-from-a-url)), with the repo's OpenSpec store, using your Claude Code settings, skills and `CLAUDE.md`. Type a message or a skill such as `/openspec-explore`. Git is your undo.
- It runs on your Claude Code **subscription sign-in**; API key variables are not passed to it.
- **Buttons** send a workflow step for you: **Explore**, **Design** (`/openspec-propose`), **Apply** and **Archive**, for the change picked in the Changes view. The one that fits its phase is highlighted; none has to come before another. Hover to see what will be sent. **Save exploration** asks the agent to write the conversation's findings into a change's `explore.md`.
- **Apply on several changes:** tick two or more in-progress changes in the Changes list and **Apply** runs them one after another, each in a new conversation. They run in list order, except that a change runs after the ticked changes it must start after. That is read from one line of its `tasks.md`, the first that begins with "Start after", with the names in backticks: "Start after `add-login` and `add-users` are done." A dependency worded differently is not seen. Just before each change starts, the engine checks those names. A prerequisite is done when it is archived or all its tasks are ticked. If one is not done, or is not a known change, the change is **skipped** with the reason shown, and the queue goes on. Changes that wait for each other are all skipped. A failed or stopped turn ends the queue. Apply on a single change does not check this line.
- **Archive on several changes:** the Changes list also has a checkbox beside each **ready to archive** change. With two or more changes ticked, **Archive** archives the ticked ready-to-archive ones one after another, each in a new conversation, in list order except that a change runs after the ticked changes it says it must start after. Nothing else is checked for Archive, and two archives never write the main specs at once. A mixed selection is not an error: **Apply** acts only on the ticked in-progress changes and **Archive** only on the ticked ready-to-archive ones; the others are shown as **skipped** with the reason and add no turn to the log. With two or more ticked and only one matching, that one runs as a queue of one; the picked change is never used instead. A button with no matching ticked change is disabled. A failed or stopped turn ends the queue. With none or one ticked, Archive acts on the picked change as before.
- **Request change** and **Approve** are links above each document of a change. Request change sends your comment, the change and the document to the agent (`/openspec-update-change`); an archived change does not offer it. For approvals see [Decisions](#decisions).
- The line above the chat names the change picked in the **Changes** view and its phase: explore, design, build or archive. Both are sent with each message. In the other views no change is selected. The phase blocks nothing.
- **Permissions:** what your settings already allow runs. Anything else is shown in full with **Allow once**, **Allow session** (that tool with that command or file) or **Deny**, and waits for you. The agent's questions appear the same way.
- **Accept All** (beside Save exploration) answers permission requests with yes, including one already waiting. It is off by default, covers one repo's conversation, and is off again after **New conversation** or an engine restart. Each command it accepts is logged and shown. Questions still wait for you, and deny rules in your settings still apply. **A call that looks destructive still waits for you:** `rm`, `git reset --hard`, `git clean`, a forced push, SQL `DELETE`/`DROP`/`TRUNCATE`, `rmtree` and the like. The check reads the command's text, so **it can miss things**: a script or program the agent runs can delete files without any of those words. The one exception is cleaning up a scratch folder: `rm`/`rmdir` whose every target is inside `/tmp`, `/var/tmp`, `$TMPDIR` or a variable set once from `mktemp` (`d=$(mktemp -d); ...; rm -rf "$d"`) is let through; a `..`, a glob, a bare `/tmp` or anything else in the command still waits. Calls your settings already allow are never asked about, destructive or not.
- **Sync Now** (next to Accept All) answers the archive's sync question ahead of time. While it is on, the Archive request, for one change or each change of a ticked batch, carries one more sentence: sync the specs now if they need it, and do not ask (`actions.SYNC_NOW`). It is held like Accept All (per conversation, carried through a queue, off after New conversation or a restart, `POST /chat/sync-now`) and is separate from it: Accept All answers permission requests, Sync Now only that question, and a change whose specs cannot be synced, or any other question, still waits. The engine does not read the agent's question; the answer is in the request, so it does not depend on the skill's wording. For a hands-off archive turn on both.
- **Copy** under each finished turn puts the agent's reply on the clipboard as markdown.
- **Stop** ends the turn (it does not pause it) and denies what was waiting. Files already changed stay changed; send another message to go on. Each repo keeps one conversation, also across engine restarts, until **New conversation**. A restart denies what was waiting.
- **The log** (the database) records messages, actions, your answers, and each turn's time and token counts. It does not hold hidden reasoning or command output. After each turn the page is refreshed, which rewrites `roadmap.graph.yaml`.
- **Chat Log** (the second page, linked at the top of the sidebar) keeps its filters and list in the sidebar. It lists every recorded conversation, open or closed and also of repos that are no longer registered, newest activity first. Filter by repo, change and the date from which there was activity, and search (ignoring case) what you sent, the agent's replies and questions, errors, and the commands and file paths of its actions. Pick one to read it turn by turn: the time, change and phase, how it ended, the duration, the model the agent reported and the reported token counts. Each turn's actions and permission answers are collapsed, with their number and the number denied, refused and accepted automatically visible; open them to see each command in full. The page only reads, so it changes nothing and a running turn goes on. Command output and hidden reasoning are not recorded, so they are not there.
- The Console has no git buttons. The agent can commit or push if you ask, with your own git setup and permissions.
- An agent you allow to run `curl` could call the engine on this machine. Read a command before allowing it.
- If a turn fails naming the model, check `ANTHROPIC_MODEL` in the shell that runs the engine: it overrides your settings.

**Agent SDK** instead of `claude -p` (same behaviour):

```bash
pip install -e '.[sdk]'
OPENSPEC_UI_RUNNER=sdk openspec-console serve
```

### Worktrees, for repos cloned from a URL

A repo registered from **your own folder** is worked in directly: one folder, one conversation, one turn at a time. Nothing in this section applies to it. A repo registered **by URL** is cloned into `OPENSPEC_UI_WORKTREE_DIR`, and there several changes can be worked on at once. (If its OpenSpec documents are inside the code repo itself, it is treated like an own folder.)

- **One worktree, branch and conversation per change.** At a change's first turn the engine makes `<worktree dir>/.changes/<clone>/<change>` on the branch `openspec/<change>`, from the remote's default branch, or continues that branch if it exists. With no change selected, the agent works in the clone. Stop, Accept All and New conversation are about the conversation shown. If the worktree cannot be made, the turn ends with the reason and no agent starts.
- **What you said while exploring** with no change selected is not in the change's conversation. Use **Save exploration**.
- **Files git does not hold**, such as `.env` or `node_modules/`, are not in a new worktree. The chat names them; nothing is copied. Permission rules in an ignored `.claude/settings.local.json` are among them.
- **Blocked:** a second turn on the same change, a turn on a change that waits in a queue, and a second **Archive** in the same repo, since both write the main specs. "Archive it" typed in your own words is not recognized as an Archive.
- **Warned about, never blocked:** another open change that modifies the same spec, and another worktree that changed the same files. Files are compared when a turn ends, so later edits made outside the Console are not seen until the next turn.
- **Elsewhere in the repo:** the top of the chat links to other changes that are running or wait for your answer.
- **Apply on several changes** runs each in its worktree and leaves the repo's other changes free. A change is skipped while one it must start after has a branch that is not merged, because its code would be missing. A worktree made before that merge does not get the merged code by itself; ask the agent to update the branch.
- **Committing, pushing and pull requests** are yours to do, or to ask the agent for. The Console has no buttons for them.
- **Remove worktree** is offered on an archived change that still has one. It needs a merged pull request on GitHub whose last commit is the one the branch holds (so squash merges work), and nothing uncommitted. It lists the ignored files that will be deleted and asks first. It uses the GitHub CLI, `gh`, signed in. Without it, or on another host, the page shows the git commands to do it yourself.
- **Not covered:** two engines on the same clones, work done in a terminal, and an agent that leaves its worktree. All agents run under one account with its git credentials, so this alone does not make the engine safe to share with a team.

After updating to this version, run `openspec-console migrate` (`serve` stops and says so when the schema is older).

### Decisions

Decisions are kept in `openspec/decisions.yaml` of the repo's OpenSpec root, for you to commit. The file is the record, not the database; no file means no decisions. The **Decisions** view lists them, pending ones first, and the view picker shows how many are pending.

- **The agent's questions** are added as pending, and the agent waits. Answer in the chat or in the Decisions view. If the turn no longer waits, because you stopped it or the engine restarted, the question stays pending and your answer is sent as the next message of the repo's conversation. Permission requests are only logged; they are not decisions.
- **Approve** records that you approved one document (proposal, design, tasks or a spec delta) as it is now. It is optional, nothing waits for it, and there is no approval of a whole change. If the document is edited later, the page says it changed since approval. If it changed after the page showed it, Approve is refused, so read it again first.
- **By hand:** a file with one list named `decisions`. A pending entry needs an `id`, a `status` and a `question`:

  ```yaml
  decisions:
  - id: ship-friday
    status: pending          # pending | answered | approved
    change: add-login        # optional
    question: Ship on Friday?
    options: [Ship, Wait]    # optional
  ```

  Answering such an entry records the answer and starts no agent. The Console adds entries and fills pending ones, and never changes a resolved one. It rewrites the file when it does, so YAML comments are lost. A file it cannot read is reported and left as it is.
- The agent is told not to edit entries. That is an instruction, not a lock.
- Engines that write the file at the same moment take turns, using a lock file in the checkout's `.git` folder. It is held only while writing, for at most 10 seconds of waiting. Edits by hand or by an agent do not take it.

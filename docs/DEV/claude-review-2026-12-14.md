# Claude review of `gemini-chat-2026-12-14.md`

Date: 2026-12-14 Status: DRAFT, awaiting replies on every `[REPLY]` item below.

Reply in place: write your answer on the line after `[REPLY]` (or after the question). Once the open items are settled, I start the OpenSpec workflow (explore -> propose -> apply), using OpenSpec to build openspec-ui, and the working demo becomes the pitch for an initial pilot.

Repo state at review time: `docs/` and an empty, default-config `openspec/` (no specs, no changes). This is a review of the idea, not of code.

---

## 1. What the Gemini chat settled

- **Concept:** a chat-style web app over OpenSpec. The human only clarifies, answers, reviews and approves; the agent's visible work (messages, tool calls, file edits, tests) is traceable.
- **Stack:** Streamlit (thin client) + FastAPI (engine) + SQLite.
- **Name:** `openspec-ui`. **U** = you (the agent), **I** = me (the human developer). OpenSpec is the auditable artifact layer that "breaks free" of vibe coding.
- **Engine idea:** FastAPI runs `claude -p --output-format stream-json`, `openspec`, and `git worktree`. A state machine over OpenSpec gates renders decision cards (`needs_choice`, `needs_clarification`, `ready_for_approval`).
- **Not decided:** the hard parts (agent-to-human protocol, source of truth, security, scope). The chat ended with an offer to scaffold.

---

## 2. Opinion

### What is strong

- **The pitch is good.** Intent in, approval gates, full trace out. For a workplace audience the audit trail is the value, not the chat UI.
- **The thin-client split is right.** All logic in FastAPI makes a React v2 a swap, not a rewrite. This is the one durable decision in the chat.
- **OpenSpec fits as a gate model.** Proposal, design, specs and tasks are natural human-review checkpoints. A UI that makes reviewing them easy fills a real gap.

### What I would challenge

```
  Gemini's picture                     Reality check
  ----------------                     -------------
  "state machine over gates"     -->   OpenSpec has NO runtime state machine.
                                       It is files + CLI. Gates are artifact
                                       status (openspec status --json).
                                       Your "state" = derived from the filesystem.

  "decision cards via JSON       -->   claude -p does not emit needs_choice
   schema statuses"                    natively. YOU must define that protocol
                                       (structured output / --json-schema) and
                                       handle drift. This is the hardest part.

  "SQLite is source of truth"    -->   Two sources of truth: openspec/ files
                                       (git) and SQLite. Pick one as canonical.
```

1. **Two sources of truth is the main architectural risk.** Proposal: git and `openspec/` are canonical; SQLite is an index of runs, decisions and trace spans that points at commit SHAs. Otherwise the audit trail can disagree with the real artifacts, which defeats the purpose.
   - [REPLY] git and openspec/ are the main sources of truth, but DB store can store additional metadata or user feedback which may not captured in filesystem

2. **The agent-to-human protocol is the real POC.** The pitch depends on the agent reliably pausing to ask instead of guessing. Everything else is plumbing. Prove this first with a thin vertical slice.
3. **Traceability needs honest scoping.** stream-json gives tool calls, file edits, test output and visible messages. It does not give hidden reasoning. "How the agent thinks" must be pitched as "what the agent said and did", or the claim will be challenged at work.
4. **Security.** A web service that spawns an autonomous agent with shell access needs per-run worktrees, a permission policy and sandboxing, even in v1. Safe framing for the pilot: single-user, local, no shared server.
   - [REPLY] Is "single-user, runs on the developer's own machine" acceptable for the pilot? If a shared server is expected, say so, because it changes the design a lot. [WEN] the purpose of POC is to demo the value of OpenSpec at our workplace. initially for single-user using streamlit, once approved, we will go for enterprise grade.

5. **Streamlit is fine for v1 but a weak fit** for long-running streaming and gated chat. Treat v1 as potentially throwaway; the FastAPI engine is the asset.
   - [REPLY] Keep Streamlit for v1 (my recommendation), or go straight to a different frontend? [WEN] streamlit is for demo only
6. **Check the landscape before pitching.** Agent dashboards exist and Claude Code has its own UI. The differentiator is the OpenSpec-centred approval flow with an audit trail. Be ready to answer "why not just use X?".
   - [REPLY] Do you know which tools your workplace already uses for agent coding? It shapes the pitch. [WEN] we use claude-code

---

## 3. Clarifying questions (settle these first)

1. **Audience and goal.** Is the pitch "this is feasible" (a demo) or "let's adopt this" (a pilot with real users)? That decides how much to invest in security, multi-user support and polish.
   - [REPLY] You said "initial pilot". Confirm: demo first, then pilot with how many people / which team? [WEN] I build the demo, if it goes well, we will rollout to my team, my department, then division/enterprise
2. **Which agent?** The chat assumes `claude -p`. Lock v1 to Claude Code, or build an adapter layer from day one for other agents?
   - [REPLY] Recommendation: lock to Claude Code for v1, keep the runner behind one interface. [WEN] Claude Code
3. **Scope of "chat".** Start from a blank prompt ("add feature X") in a new repo, or point at an existing repo that already has code and specs? The second is the realistic workplace case.
   - [REPLY] Which one for the demo? [WEN] we will do both, but start with an existing repo. However, I have an idea to stress test openspec by creating a complete functional spec out of an existing repo, and ask openspec to build it from scratch

4. **Demo target repo.** Which repo will the demo run against (a toy project, or a real work repo)?
   - [REPLY] a real work repo
5. **First users.** Developers only, or also PMs and reviewers who approve without touching code? 
   - [REPLY] the artifacts can be reviewed by PMs
6. **Approval inputs.** Should the approve step show test and CI results next to the diff?
   - [REPLY] absolutely, we will have test and CI results as evidence

---

## 4. Suggested POC shape

```
  Slice 1: engine only, no UI
     openspec new change -> claude -p (explore/propose) -> pause
     -> record decision -> resume -> apply -> tests -> trace
  Slice 2: read-only viewer (Streamlit)
     list changes, show artifacts + diff + trace timeline
  Slice 3: interactive gates
     decision cards, approve / request changes
```

- Slice 1 is the riskiest and decides whether the pitch works, so it goes first.
- Slice 2 is cheap and already makes a credible demo.
- Slice 3 delivers the "chat" experience.
  - [REPLY] Agree with this ordering? If the demo needs the interactive part sooner, say so. [WEN] this chat is  NOT for the normal vibe-coding, which developer can use CLI already, rather it enables the critical decision/check points, makes the "vibe-coding" auditable.



### Questions still open

[REPLY] Checkpoints. Which gates are mandatory? My default is approve proposal, approve design, approve tasks, approve before apply, and approve after tests and CI. Mid-implementation questions would be raised by the agent. Tell me what to add or drop.

[WEN] your default looks good

[REPLY] PM access in the demo. Screen-share, or an exported static review page? I'd lean toward an export, because it also works as a permanent audit record.

[WEN] they can check artifacts in github, but ignore PM for now, 

[REPLY] Test and CI evidence. What does the demo repo use to run tests (pytest, npm, other)? Where does CI run (GitHub Actions, Jenkins, other)? For the demo I'd start with local test output and add CI status as a second step.

[WEN] ignore CI for demo, we use pytest, npm locally

[REPLY] Stress test timing. Is it part of the pilot pitch, or a later experiment after the demo works?

[WEN] after 1st demo

---

## 5. Proposed workflow once we agree

1. You answer the `[REPLY]` items above.
2. I update this document with the agreed decisions.
3. I add project `context` and `rules` to `openspec/config.yaml` (stack, "git is canonical", scope of traceability, v1 single-user local). Only after your yes.
4. I create the first OpenSpec change for Slice 1 (proposal, design, specs, tasks) via `openspec new change`. Only after your yes.
5. Apply the tasks, building openspec-ui with OpenSpec itself, keeping the change history as pilot evidence ("built with the tool it demonstrates").

Nothing beyond this document has been written.

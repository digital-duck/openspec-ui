# add-console-actions, task 3.1

> In a real browser on a registered repo, run propose, apply, answer one agent question, approve two documents and archive;
> confirm `decisions.yaml` and the log.

The tests use a scripted agent. This is the only check of the whole flow with real Claude Code, on your subscription.

It uses the **`notes`** repo (small, no open changes) and a throwaway change, **`add-console-check`**, that adds one small
Markdown file. Any other clean registered repo works too; then replace `notes` and the paths below.

| What | Where |
|---|---|
| Code | `~/projects/digital-duck/notes` |
| OpenSpec store | `~/openspec/graph-store/notes` |
| Decisions | `~/openspec/graph-store/notes/openspec/decisions.yaml` |

## 1. Before you start

1. Check that both places are clean. Both commands should print nothing. If they don't, commit that work first or pick another
   repo, because the cleanup at the end throws changes away.

   ```bash
   git -C ~/projects/digital-duck/notes status --short
   git -C ~/openspec/graph-store status --short notes
   ```

2. Open http://127.0.0.1:8501, pick **notes** under Repo and open the **View** dropdown.
   - [ ] It lists **Decisions**. If not, the engine or page is running old code: stop both, start `openspec-ui serve` and
         `openspec-ui ui` again, and reload.
3. Leave **Accept All** off, so you see each permission request. Allow what is needed for this change. Deny any commit or push.
4. If the repo already has a conversation, click **New conversation**.

## 2. Propose

5. Send this in the chat. (The **Design** button sends the same skill, but without a description.)

   ```text
   /openspec-propose add-console-check (store `notes`)

   Add one file, docs/console-check.md, with a one-line greeting. Keep every document very short.
   The first task must be: "Ask the user with AskUserQuestion whether the greeting is formal or casual".
   Do not ask me that now; ask it when the change is applied. Do not commit or push anything.
   ```

6. If it asks something now, answer it. That is fine, and it adds one more decision.
7. When the turn ends, open the **Changes** view and pick `add-console-check`.
   - [ ] The change is listed without clicking Refresh, with its proposal and tasks in tabs.

## 3. Approve two documents

8. On the **proposal** tab, click **Approve** above the text.
   - [ ] It is replaced by "Approved on ... by local".
   - [ ] The other tabs still offer Approve, and nothing offers to approve the whole change.
9. On the **tasks** tab, click **Approve**.

## 4. Apply, and answer the agent's question

10. Still on `add-console-check`, click **Apply**. Allow the permission requests until it asks formal or casual.
    - [ ] The question is shown in the chat, and the agent waits.
    - [ ] The View dropdown shows **Decisions (1)**.
11. Open the **Decisions** view.
    - [ ] The question is first in the list, with its options, an answer box and the change `add-console-check`.
12. Answer **here**, not in the chat.
    - [ ] The turn goes on by itself, and the count in the dropdown is gone.
13. When the turn ends, go back to the change in the **Changes** view.
    - [ ] `docs/console-check.md` exists and has the style you chose.
    - [ ] The **tasks** tab says "Changed since it was approved on ...", because the agent ticked its boxes.
    - [ ] The **proposal** tab still says "Approved on ...".

If tasks are left open, ask the agent to finish them before you go on.

## 5. Archive

14. Click **Archive**. It normally asks whether to sync the specs. Pick any option that archives, this time **in the chat**.
    - [ ] The change is listed as done (archived).
    - [ ] Its proposal tab still says "Approved on ...", and there is no **Request change** link.

## 6. Check the record

15. Look at the decisions file:

    ```bash
    cat ~/openspec/graph-store/notes/openspec/decisions.yaml
    ```

    - [ ] Two `approved` entries, one with `document: proposal` and one with `document: tasks`, each with a `fingerprint`, `by`
          and `at`.
    - [ ] An `answered` entry for the greeting with your answer, `asked_by: agent` and `change: add-console-check`.
    - [ ] An `answered` entry for each other question you answered, for example the one about syncing.
    - [ ] No `pending` entries, and none for the permission requests.

16. Open the **Chat Log** page and pick the `notes` conversation.
    - [ ] It has the propose, apply and archive turns, each with a duration, token counts and the model.
    - [ ] The questions show with your answers.
    - [ ] The permission requests you answered are under the turns' actions as "you answered".

## 7. Optional: answer after a restart

Not needed for 3.1. It is covered by tests and was tried in a browser, but only with the scripted agent.

17. In the `notes` chat, send: `Use AskUserQuestion to ask me whether I prefer tea or coffee, then repeat my answer.`
18. While it waits, stop `openspec-ui serve` with Ctrl+C and start it again.
    - [ ] The Decisions view still shows the question as pending.
19. Answer it there.
    - [ ] A new turn starts in the same conversation, and the agent repeats your answer.

## 8. Clean up

Skip this if you want to keep the example. Look at what changed first; it should all come from this check:

```bash
git -C ~/projects/digital-duck/notes status --short
git -C ~/openspec/graph-store status --short notes
```

If so, and both were clean in step 1, preview what would be deleted, then undo it:

```bash
# preview: lists untracked files, deletes nothing
git -C ~/projects/digital-duck/notes clean -nd
git -C ~/openspec/graph-store clean -nd notes

# undo: this cannot be reverted
git -C ~/projects/digital-duck/notes restore . && git -C ~/projects/digital-duck/notes clean -fd
git -C ~/openspec/graph-store restore notes && git -C ~/openspec/graph-store clean -fd notes
```

Keep the `notes` in the `graph-store` commands. That repo also holds the uncommitted work of other stores, `ui` among them.
The conversation stays in the Chat Log.

## Result

**It fails if** a turn can't start or finish, a question is not in `decisions.yaml` or your answer does not reach the agent, an
approval is missing or covers more than one document, or the Chat Log lacks a turn. Note the step and what you saw, and leave
3.1 open.

**If every box in parts 1 to 6 holds,** tick 3.1 in
`~/openspec/graph-store/ui/openspec/changes/add-console-actions/tasks.md`, or ask in the chat: "tick task 3.1 for
add-console-actions and archive".

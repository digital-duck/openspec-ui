Task 3.1 is a smoke test of what's left after the deletions. It's one chat turn with a permission prompt, then reading it back in the Chat Log. Here are the steps and what to check at each one.

**Start it**
1. In one terminal, `alembic upgrade head`, then `openspec-console serve`.
2. In another, `openspec-console ui` and open http://127.0.0.1:8501. Use the real agent, not `--demo`, because the demo agent never asks for permission.

**Run one turn**
3. Pick a registered repo that has a code folder.
4. Send a message that forces a permission prompt, for example "run `ls` with Bash and tell me what's in the folder". The command needs to be one your Claude Code settings don't already allow.
5. Check that:
   - The prompt shows the full command with **Allow session**, **Allow once** and **Deny**, and the agent waits.
   - After you answer, the turn finishes.
   - The page works with no gated-workflow routes: no errors about `/runs`, and the roadmap and chat both load.

**Read it back**
6. Click **Chat Log** in the top navigation, and check that:
   - Your conversation is listed with the right repo, change and turn count.
   - Searching for a word from the command (such as `ls`) finds it and shows the matching line.
   - Opening the conversation shows your message, the reply, the duration and token counts, and a collapsed actions section with the permission answer you gave. It should say "you answered".
   - Open the actions and check that the command is shown in full.
7. Switch back to the Console and check that the chat and the sidebar layout are the same as before. This is also the unchecked browser check for 2.3 in `add-chat-log-page`, so one pass covers both.

**What would count as a failure**
- A turn that can't start or finish.
- A missing prompt, a missing log entry, or a Chat Log page that errors.
- Anything that suggests I removed shared code by mistake, such as a missing import. The test suite is green, but it uses a fake agent. This run is the only check against the real Claude Code runner.

If all of that holds, tick 3.1 in `tasks.md`. Tell me if you'd like me to tick it and archive the change.
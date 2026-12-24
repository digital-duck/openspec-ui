# add-change-worktrees, task 7.2

> With a throwaway GitHub repo registered by URL, in a real browser and with the real agent (both runners): run two changes at
> once, answer a prompt in each, restart the engine and continue one, merge a pull request by squashing, archive, and remove the worktree.

The tests use real git but a scripted agent and a stand-in for `gh`. This is the only check with real Claude Code and GitHub. It
uses your subscription and creates a private GitHub repo.

## 0. upgrade gh
```bash
gh --version 
# gh version 2.4.0+dfsg1 (2022-03-23 Ubuntu 2.4.0+dfsg1-2)

# 1. add GitHub's signing key and repo
(type -p wget >/dev/null || (sudo apt update && sudo apt install wget -y)) \
  && sudo mkdir -p -m 755 /etc/apt/keyrings \
  && wget -qO- https://cli.github.com/packages/githubcli-archive-keyring.gpg | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg > /dev/null \
  && sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg \
  && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | sudo tee /etc/apt/sources.list.d/github-cli.list > /dev/null

# 2. install the newer one over the Ubuntu package
sudo apt update
sudo apt install gh -y

# 3. check
gh --version
# gh version 2.108.0 (2026-12-16)
```


## 1. Before you start

1. Update the database, which adds one empty column, and restart the engine and the page:

   ```bash
   conda activate graf
   cd ~/openspec/openspec-ui && alembic upgrade head
   ```

2. `gh auth status` says you are signed in.
3. Create a throwaway repo and register it **by URL**:

   ```bash
   # gh repo create wt-check --private --add-readme
   graph-store register "$(gh repo view PocketFlow --json sshUrl -q .sshUrl)"
   graph-store locations | grep -A1 pocketflow      # its folder is under ~/openspec/worktree
   ```

   Do not clone it yourself first: `register` clones it and refuses a folder that is already there with a different form of the
   URL (https against ssh). The store id is the folder name in lower case, **`pocketflow`**; the folder, the GitHub repo and the
   `.changes` paths below keep `PocketFlow`.

4. Registering writes `openspec/config.yaml` into the clone. Commit and push it there, or the worktrees will not have it:

   ```bash
   cd ~/openspec/worktree/PocketFlow && git add openspec && git commit -m "Use the store" && git push
   echo SECRET=1 > .env && echo .env >> .git/info/exclude
   ```

## 2. Two changes at once

5. In the Console pick **pocketflow**, no change selected, Accept All off. Send, one after the other:

   ```text
   /openspec-propose add-one (store `pocketflow`) Add one.txt with one line. Keep every document very short. Do not commit.
   /openspec-propose add-two (store `pocketflow`) Add two.txt with one line. Keep every document very short. Do not commit.
   ```

6. Pick `add-one`, click **Apply**. While it runs, pick `add-two` and click **Apply**.
   - [ ] The line above the chat names `openspec/add-one` or `openspec/add-two`, and each has its own conversation.
   - [ ] Each chat says that `.env` is not in its folder.
   - [ ] While one waits for an answer and you look at the other, a link at the top says so within a few seconds.
7. Answer the prompts in each.
   - [ ] `ls ~/openspec/worktree/.changes/PocketFlow/*` shows `one.txt` only in `add-one` and `two.txt` only in `add-two`.

## 3. Restart, and the other runner

8. Stop and start `openspec-ui serve`. In `add-one` ask "Which file did you add?"
   - [ ] It knows, so the conversation went on.
9. On the Settings page choose the **Agent SDK** (`pip install -e '.[sdk]'` first). Ask the same in `add-two`.
   - [ ] It knows, and it works in the same folder.

## 4. Merge, archive, remove

10. In `add-one` ask: `Commit one.txt, push the branch and open a pull request.` Then merge it by squashing:

    ```bash
    cd ~/openspec/worktree/PocketFlow && gh pr merge openspec/add-one --squash
    ```

11. Click **Archive** on `add-one`. When it is archived, click **Remove worktree**.
    - [ ] It says the pull request is merged, and asks. After **Remove it** the folder and the local branch are gone.
12. Archive `add-two` without a pull request and click **Remove worktree**.
    - [ ] It is refused with the reason: uncommitted files, or no merged pull request.

## 5. Clean up

Look before deleting. These remove only what this check made; the first one deletes the GitHub repo for good and may first need
`gh auth refresh -s delete_repo`.

```bash
gh repo delete PocketFlow
rm -rf ~/openspec/worktree/PocketFlow ~/openspec/worktree/.changes/PocketFlow
```

In the `graph-store` checkout, undo what registering `pocketflow` added (its folder, its entry in the registry and README), and run
`openspec store unregister pocketflow`.

## Result

If every box holds, tick 7.2. If not, note the step and what you saw, and leave it open.

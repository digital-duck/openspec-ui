# Verify: the Console with both stores (private `graph-store`, public `openspec-store`)

Manual check of the changes `read-several-checkouts`, `select-store-then-repo` and `default-to-openspec-store`.
Automated coverage: `pytest` (hermetic two-checkout tests) and `OPENSPEC_UI_REGRESSION=1 pytest -m regression` (real `zinet`, read only).

## Set up

```bash
conda activate graf
pip install -e ~/openspec/openspec-store/openspec_store   # gives you the openspec-store command (includes the help-text fix)
cd ~/openspec/openspec-ui
pip install -e .                                          # re-reads pyproject; pulls the dependency declaration
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
openspec-console serve                                         # terminal 1
openspec-console ui                                            # terminal 2, then http://127.0.0.1:8501
```

If `pip install -e .` fetches `openspec-store` from GitHub, that is the pushed version and it overwrites your editable
install. Run the editable `openspec-store` install again afterwards.

## Checks

- [x] **1. Settings page.** It shows `openspec-store` as the command, its version, and both checkouts.
- [ ] **2. Console sidebar.** A **Store** dropdown with `graph-store` and `openspec-store` is above **Repo**.
  Picking `openspec-store` lists `zinet`, `notes` and the other public repos. `zinet` has its code folder, so its chat is not disabled.
  Picking `graph-store` lists the private repos (for example `ui`), also with code folders.
- [x] **3. Switching store.** Picking another store selects that store's first repo and drops the open entry.
- [x] **4. Old links.**
  - `http://127.0.0.1:8501/?repo=zinet&view=specs` (no `store`) lands in `openspec-store` with `zinet` selected.
  - `http://127.0.0.1:8501/?store=graph-store&repo=zinet` shows `zinet` in `openspec-store`, with a note that the link named another store.
  - After the page loads, the address shows `store=openspec-store`.
- [x] **5. `zinet` roadmap.** `zinet` has no roadmap file yet, so the page says "No roadmap yet".
  Do **not** click Refresh: it writes `roadmap.graph.yaml` into the public `zinet` store.
- [ ] **6. One store.** Unset `OPENSPEC_UI_STORE_DIR` (or give one checkout), restart the engine: no Store dropdown appears and addresses carry no `store`.
- [x] **7. Old command.** `OPENSPEC_UI_STORE_COMMAND=graph-store` still works (Settings shows it).

Report anything wrong or confusing, especially in the Store dropdown.

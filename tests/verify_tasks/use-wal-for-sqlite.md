# Verify: two Console instances on one database (`use-wal-for-sqlite`)

Manual check of task 3.2 of the change `use-wal-for-sqlite` (capability `database-access`): every SQLite connection waits
up to 30 seconds for a lock, and the database runs in WAL mode, so two tabs or two instances can share one file.
Automated coverage: `tests/test_database_access.py` (lock wait, reader during a write, an old file switched, two processes
writing) and the whole suite (566 passed, 3 skipped).

Two instances share one set of records. Conversations, the Chat Log and decisions are keyed by repo id, so both instances
show the same conversation for the same repo. That is expected; this check is about errors, not about isolation.

## Set up

Stop any running `openspec-console serve` and `openspec-console ui` first: the code change is only loaded on a start.

Instance A: engine 8001, pages 8501. These are now the defaults, so A needs no port settings.
Instance B: engine 8002, pages 8502.
**Instance B sets `OPENSPEC_UI_BIND_PORT=8002` in both of its terminals**: the pages derive the engine address from it.
Use the same `OPENSPEC_UI_STORE_DIR` as you normally do, and do not set `OPENSPEC_UI_DATABASE_URL`, so both use the default file.

```bash
# Terminal 1: instance A engine
conda activate graf
cd ~/openspec/openspec-ui && pip install -e .
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
openspec-console serve

# Terminal 2: instance A pages        -> http://127.0.0.1:8501
conda activate graf
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
openspec-console ui

# Terminal 3: instance B engine
conda activate graf
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
export OPENSPEC_UI_BIND_PORT=8002
openspec-console serve

# Terminal 4: instance B pages        -> http://127.0.0.1:8502
conda activate graf
export OPENSPEC_UI_STORE_DIR=~/openspec/graph-store:~/openspec/openspec-store
export OPENSPEC_UI_BIND_PORT=8002
openspec-console ui --port 8502
```

`serve` must start in terminals 1 and 3 without a message. If it says to run `openspec-console migrate`, run that once and start again.

## Checks

- [ ] **1. WAL is on.** In any terminal:
  ```bash
  sqlite3 ~/openspec/data/openspec-ui/openspec-ui.sqlite3 "PRAGMA journal_mode"
  ```
  It prints `wal`. While both engines run, `ls ~/openspec/data/openspec-ui/` also shows `openspec-ui.sqlite3-wal` and
  `openspec-ui.sqlite3-shm`.
- [ ] **2. Both instances start and read.** Open `http://127.0.0.1:8501` and `http://127.0.0.1:8502`. Both list the stores and repos.
  Settings on 8501 shows the engine at port 8001, and on 8502 at port 8002.
- [ ] **3. One writes, the other sees it.** On 8501 send a short message in a repo's chat. On 8502 open **Chat Log**,
  pick the same repo, and reload the page (F5). The message and the reply appear. Neither page shows an error.
  (To avoid API calls, start both engines with `openspec-console serve --demo`.)
- [ ] **4. Both write together.** On 8501 and on 8502 send a message in each within a few seconds of each other (use a
  different repo in each if the agent is busy). Both turns finish and both appear in the Chat Log.
  Neither terminal prints `database is locked`.
- [ ] **5. Two tabs on one instance.** Open a second tab on `http://127.0.0.1:8501` and repeat check 4 between the two
  tabs. This is the case that failed before. No error appears, and the Chat Log shows both turns.
- [ ] **6. Terminal output.** Look at terminals 1 and 3 after the checks: no `OperationalError`, no `database is locked`,
  no traceback.
- [ ] **7. Clean stop.** Stop all four terminals with Ctrl-C. Then `ls ~/openspec/data/openspec-ui/` shows no `-wal` or
  `-shm` file (SQLite removes them on the last close), and `sqlite3 ... "PRAGMA journal_mode"` still prints `wal`.
  Start instance A again: the earlier messages are still in the Chat Log.

## If something fails

- `database is locked` in a terminal: note which action did it, and how long the other action had been running. The wait
  is 30 seconds, so this means a write was held that long, which should not happen.
- A page cannot reach its engine, or shows the other instance's engine: an instance-B terminal is missing `OPENSPEC_UI_BIND_PORT=8002`, or instance A's terminal has a leftover `OPENSPEC_UI_BIND_PORT` from an earlier session (`unset OPENSPEC_UI_BIND_PORT`).
- `PRAGMA journal_mode` prints `delete`: the engines still run the old code. Stop them, run `pip install -e .` in the
  `graf` env, and start again.
- The database folder is on a network or synced disk: SQLite cannot use WAL there and keeps `delete`. The Console still
  works with the 30-second wait; move the database to a local disk with `OPENSPEC_UI_DATABASE_URL`.

When all seven pass, tell me and I will archive the change `use-wal-for-sqlite`. Committing, tagging `v0.1.1` and the
PyPI upload are separate steps that wait for your go-ahead.

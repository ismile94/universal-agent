Install Universal Agent V5 in the current repository using the supplied package files (do not regenerate them with AI). The package lives at `<PACKAGE_PATH>` (ask me if you do not know it).

0. If the package is only a GitHub URL, clone it into a temporary folder outside this project first (never inside it) and use that folder as `<PACKAGE_PATH>`.
1. Run `python <PACKAGE_PATH>/scripts/ua_install.py install --target . --dry-run` and show me the plan. Wait for my approval before writing anything.
2. After approval run the same command without `--dry-run` (default profile `standard`; use `--profile minimal` if I ask for no hooks, `--profile strict` only if I ask for the Read guard and deny rules).
3. Run `python scripts/project_index.py rebuild`, `python scripts/project_index.py checkpoint`, then `python scripts/ua_install.py doctor`.
4. Do not commit, push, run `git init`, or touch anything outside the plan. Never read or log secrets.
5. This also upgrades an existing V4 install: the old "Universal Agent Rules V4" section of `AGENTS.md` is replaced by the V5 block and everything else in the file is kept. Tell me if you see it in the plan.
6. Report each capability as PASS / FIXED / FAILED / UNTESTED / LIMITATION and list every created or changed file.

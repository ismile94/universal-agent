Install Universal Agent V5 in the current repository using the supplied package files (do not regenerate them with AI). The package lives at `<PACKAGE_PATH>` (ask me if you do not know it).

1. Run `python <PACKAGE_PATH>/scripts/ua_install.py install --target . --dry-run` and show me the plan. Wait for my approval before writing anything.
2. After approval run the same command without `--dry-run` (default profile `standard`; use `--profile minimal` if I ask for no hooks, `--profile strict` only if I ask for the Read guard and deny rules).
3. Run `python scripts/project_index.py rebuild`, `python scripts/project_index.py checkpoint`, then `python scripts/ua_install.py doctor`.
4. Do not commit, push, run `git init`, or touch anything outside the plan. Never read or log secrets.
5. Report each capability as PASS / FIXED / FAILED / UNTESTED / LIMITATION and list every created or changed file.

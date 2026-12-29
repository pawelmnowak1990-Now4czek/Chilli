---
name: verify
description: Check a Chilli change end to end on this computer (real service, temporary database, save over /capture, processing, search over MCP) and collect evidence. Use before saying a change is ready, and before every commit that touches app/, db/ or extension/.
---

# verify: does a save still go in and come back?

Unit tests pass on pieces. This check runs the real service the way the Docker image starts it and walks the
owner's path: save, process, find. It needs no server, no `.env`, no API key and no internet.

## 1. Run it

```
.venv/bin/python .claude/skills/verify/verify.py
```

About 15 seconds. The last line is `PASSED` or `FAILED: n check(s)`; the exit code says the same.

- `--repo DIR` checks another copy of the code (for example one with a bug planted on purpose).
- `--keep` leaves the temporary folder with the service log, the export and the database.
- In a git worktree it takes the embedding model from the main checkout.
- "library versions as pinned" fails: the venv is older than `constraints.txt`. Reinstall the requirements first,
  because every other result is about libraries that the server does not run.

## 2. What each check stands for

Every line is a bug that reached the owner or a server, or a promise that installed phones depend on.

| Check | What went wrong once, or must not |
| --- | --- |
| library versions as pinned | local tests ran on other library versions than the server |
| upgrade of an old database | existing instances upgrade in place; the schema only grows |
| API docs closed in production | `/docs` and `/openapi.json` were public |
| MCP answers for PUBLIC_URL only | a wrong host or a missing secret must be refused |
| link: "accepted" | installed iPhone Shortcuts look for this word in the answer |
| the same link again | one link became two saves and was paid for twice |
| selected text with a zero character | the save was accepted (202) and then lost |
| photo upright, original removed | phone photos were stored sideways |
| page that refuses the server | the save failed although the browser had the page text |
| search finds each save first | the point of the product |
| a refused call says why | the assistant saw a bare error and could not correct itself |
| post imported from X bookmarks | the extension said "not saved" on a post that was saved |
| status change logged, calls counted | recall is measured from these two tables |
| restart picks up waiting saves | a deploy in the middle of processing must lose nothing |
| export holds every save | some notes were missing from the export |
| no secrets in the log | tokens must never reach logs |

## 3. Then the whole test suite, once

```
.venv/bin/pytest -q --cov=app --cov-fail-under=94
```

In **one** process, like CI. Split into parallel parts it once passed here and failed in CI: two test files each
started the MCP server, which can start only once per process.

Changed `extension/` or `setup.sh`: the suite covers them in `tests/test_extension.py` and
`tests/test_setup_script.py`. The first one skips a part when `node` is missing, so check for skipped tests (`-rs`).

## 4. What this cannot see

Report these as UNVERIFIED when the change touches them, and give the owner one short test step for each:

- a real phone (Shortcuts, Share sheet), the extension inside a browser, the iOS and Mac app;
- the quality of a real model's titles and ratings (the model here is a stand-in with fixed answers);
- fetching from X, YouTube or any real site; the Docker image; the web server and certificates.

A 202 answer is not proof that a save arrived where the owner looks. A phone can point at another instance (this
happened with a demo server): compare the address in the phone with `PUBLIC_URL`, then look for the row.

## 5. When something fails

Fix only that piece, then start again from step 1. After 3 failed fixes stop and report what was tried and what the
log shows. Do not repeat a flaky check until it passes and do not add `sleep`: find the cause.

A bug that this check missed gets its own check in `verify.py`, in the same change as the fix. Prove the check:
plant the bug in a copy (`git archive HEAD | tar -x -C <empty folder>`), run with `--repo`, see it fail.

## 6. Report

First sentence: the result. Then a short table: what was checked, result, evidence (the output line, the test count).
Everything from section 4 that the change touches: UNVERIFIED plus the owner's test step.

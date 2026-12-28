# The settings file

`.prgo/config.json`, in the project, committed. Plain JSON: no comments. Every command runs from the root
of the repository, in bash.

```json
{
  "version": 1,
  "baseBranch": "main",
  "install": "npm ci",
  "gate": [
    { "name": "types", "run": "npx tsc --noEmit" },
    { "name": "lint", "run": "npm run lint" },
    { "name": "tests", "run": "npm test" }
  ],
  "testHint": "npx vitest run <file>",
  "app": {
    "kind": "web",
    "prepare": "npm run build && npm run db:reset",
    "start": "npm run preview -- --port 4173",
    "url": "http://localhost:4173",
    "logins": [{ "role": "Admin", "how": "admin@example.test, password demo, on /login" }],
    "notes": "Orders can be edited only while they are open."
  },
  "standards": ["CLAUDE.md"],
  "background": ["docs/glossary.md"],
  "forbiddenPaths": ["infra/", "tests/setup.ts"]
}
```

| Setting | What it is | Without it |
|---|---|---|
| `version` | always `1` | required |
| `baseBranch` | where new work starts, and where pull requests go | required |
| `gate` | the checks, in order, quickest first. `name`: letters, digits, dots, hyphens. A check passes when its command exits with 0 | required |
| `app.kind` | `web` for something used in a browser, `commands` for a library or a command line tool | required |
| `app.start`, `app.url` | the command that starts the app and keeps running, and its address on this machine | required for `web` |
| `app.ready` | the address that answers once the app is up | `app.url` |
| `app.readyTimeoutSeconds` | how long to wait for it | `180` |
| `app.prepare` | runs before every start, on the final code: build, reset the sample data. It must work a second time | nothing |
| `app.stop` | for an app that keeps running after its start command ends, such as `docker compose down` | Prgo stops what it started |
| `app.logins` | test users: `role`, and `how` to log in. Invented ones only: this file is committed | none |
| `app.notes` | what someone who tries the app for the first time must know | none |
| `install` | makes a fresh copy of the project ready to work. It must not change committed files | nothing |
| `testHint` | how to run one test file, with `<file>` in place of its name | the agents find out |
| `testPaths` | where the tests are, for the guard against skipped tests: `["tests/", "**/*.check.ts"]` | the usual names |
| `gateTimeoutMinutes` | time for all the checks together | `45` |
| `standards` | the written rules that reviewers hold the work against | none |
| `background` | glossary, decisions, architecture: what the agents must know | none |
| `forbiddenPaths` | files no run may change, on top of `.github/`, `.gitlab-ci.yml`, `.claude/`, `.agents/`, `.prgo/`, `CLAUDE.md`, `AGENTS.md`. A folder ends in `/` | that list |
| `protectedBranches` | branches a run may never push to, on top of the base, `main` and `master` | those |
| `branchPrefix` | the start of a run's branch name | `prgo/` |
| `pullRequest` | `draft`, or `ready` to open a clean run ready for review | `draft` |
| `profile` | `full` or `lite` | `full` |
| `models` | the model of one step, with an effort if you like: `{"review": "sonnet:high"}`. Steps: `implement`, `review`, `triage`, `fix`, `qa`, `summary`, `runner`. Models: `opus`, `sonnet`, `haiku`, `inherit` | the profile's |

A run keeps the settings it started with.

# Preparing a cloud session

A cloud session is a fresh Linux machine with a copy of the repository. Claude's own guide has the current
steps and names: https://code.claude.com/docs/en/cloud-environments. Read it when something here does not
match what the user sees.

## What it finds, and what it does not

| It has | It does not have |
|---|---|
| everything committed in the repository | skills and plugins installed only on the user's computer |
| Node.js, Python, PHP, Ruby, Java, Go, Rust, Docker, PostgreSQL, Redis | services already running: a command must start them |
| Chrome, git, `gh` with the user's GitHub access | files that git ignores, such as `.env` |
| the common package registries | other addresses, until the user allows them |

So check these, and settle each one:

1. **Prgo is in the repository.** `python3 "${CLAUDE_SKILL_DIR}/../prgo/prgo.py" check` says so. When
   it is not, it was installed as a plugin or for the user only: have them run `npx skills add` in the
   project, for Claude Code, and commit what it adds.
2. **`install` makes a fresh copy work.** It starts the services the tests need, and creates the local
   configuration from `.env.example`. Never from a real `.env`, and never with a real key: anyone who can
   use the environment can read its variables.
3. **The machine is big enough**: 4 processors and 16 GB of memory.
4. **What must be reachable** during `install`, the checks and the app: list each address that is not a
   common package registry. The user allows them in the environment's network settings.

## The setup script

Only when `install` takes more than a minute or two, or needs a system package. It runs once as root and
its result is kept for later sessions, so runs start faster. It keeps files, not running services, and it
must end within about five minutes and without an error. Write it to `.prgo/cloud-setup.sh`:

```bash
#!/bin/bash
# Paste this into the "Setup script" of the project's cloud environment.
apt-get update && apt-get install -y <package> || true
cd <repository folder> 2>/dev/null && { <install command>; } || true
```

## What only the user can do

Give them these with the exact values filled in:

1. On claude.ai/code, connect GitHub and allow this repository.
2. In the environment menu under the message box, add an environment for this project: the setup script if
   there is one, and the addresses from point 4.
3. On a Pro plan, turn on dynamic workflows in `/config` if a run says they are off.
4. Start a session on the repository, in that environment, choose auto mode so that it does not wait for
   approvals, and type `/prgo <number>`. One session per issue: start as many as you like. They share the
   plan's usage limits. From a terminal: `claude --cloud "/prgo <number>"`.

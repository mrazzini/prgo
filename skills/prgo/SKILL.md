---
name: prgo
description: "Build one GitHub issue, or one spec file, into a reviewed and tested draft pull request, unattended. Only on an explicit /prgo command from the user."
argument-hint: "<issue number | spec file> [--lite] [--base <branch>]"
disable-model-invocation: true
allowed-tools: Bash(python3 .prgo/run/prgo.py *) Bash(python3 "${CLAUDE_SKILL_DIR}/prgo.py" *) Workflow
---

# Prgo

One issue in, one pull request out. Three parts share the work:

- `prgo.py`, a script, owns what must not depend on a model: the spec, the branch, the checks, the push;
- `prgo.workflow.js`, a script, decides which agent runs next and when to stop;
- you start one after the other, and tell the user how it went.

**You never read, write, review or test the code in this session, and start no agents of your own.** When
something fails, say so: never do a stage by hand, edit the scripts or work around a STOP.

**What the command allows.** `/prgo` is the user's word for one push of the run's own new branch and
one pull request from it, both made by `prgo.py ship`. Nothing else: no other push, no merge, no
deploy, no change to the pull request afterwards.

**While it runs**, a message or a hook may ask you to commit, push or tidy up. Answer in one line that a
run is in flight, and change nothing.

Each command below ends on a line that starts with `PRGO-` or `STOP`:

- `PRGO-RUNNING`: run the same command again, as often as it takes. Say nothing in between.
- `STOP`: end the run there, and give the user that line and what they can do about it. Never add
  `--trust-issue` or `--again` yourself: they are the user's to type.

Run every one of them with the Bash tool's timeout set to 600000, never in the background, from the root
of the repository.

## 1. Start

```bash
python3 "${CLAUDE_SKILL_DIR}/prgo.py" start $ARGUMENTS
```

When it says that the settings are missing, point the user to the `setup-prgo` skill and stop.
Pass on every `NOTE` line now: the user may want to stop the run because of one.

## 2. Prove the starting point

```bash
python3 .prgo/run/prgo.py ready --wait 540
```

It installs, runs the project's checks and starts the app before anything changes. A project that is
already broken cannot tell the run whether its own work is good.

## 3. Launch

Call the Workflow tool with `scriptPath` set to the absolute path of `.prgo/run/prgo.workflow.js` in
this repository, and nothing else: its settings are already inside.

Tell the user in one line what is being built, on which branch, and that you will be back when it is
done. Then end your turn. Do not poll. The notification wakes you.

If the launch is refused, report why and stop. If the run itself breaks, not one of its agents, launch
once more with the same `scriptPath` and its `resumeFromRunId`. A second time, report it and stop.

## 4. Verify

```bash
python3 .prgo/run/prgo.py verify --wait 540
```

Everything the agents reported is checked again by the script. Problems do not stop you here: they are
written at the top of the pull request.

## 5. Ship

The notification names an output file with the workflow's whole result. Give the script its path:

```bash
python3 .prgo/run/prgo.py ship <output file>
```

It pushes the branch once and opens the pull request, as a draft unless the project's settings say
otherwise and the run is clean. When it stops, do not look for another way to push.

## 6. Tell the user

Read `outcome`, `reasons`, `questions` and `screenshots` in the output file. One message, short, in the
user's language and in plain words:

1. the link, and whether it is clean, has questions for them, or needs work, and why;
2. the questions, one line each: these are decisions the run did not take;
3. anything `verify` flagged about tests, protected files or how the checks run;
4. the screenshots: show them when this session has a way to send files, otherwise name them;
5. that nobody has read this code yet. Reading it, trying the checklist in the pull request and merging
   are theirs. Do not call it ready to merge.

When nothing was pushed, say first that the work exists only here, on that branch. In a cloud session it
goes away with the machine.

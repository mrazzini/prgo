---
name: setup-prgo
description: "Set up /prgo for this project: find its checks, how its app starts and what a run may touch, then prove that it works. Run once per project, or again to change the settings."
disable-model-invocation: true
---

# Set up Prgo

A guided setup. You do the looking and the trying, the user does the choosing.

**One step per message.** Steps 1 to 5 each end with one question to the user. Ask it as the last line of
your message, then **stop: end your turn, call no other tool, do not start the next step**. Only the
user's reply opens the next step, and it opens it at once: do that step's work in the same turn, to its
end. Never answer for them, not even when the answer looks obvious.

Write no file before they say yes in step 6. Commit and push nothing, ever: the user does.

Put your recommended answer in every question, so that "yes" accepts it. When the repository already
answers a question, say what you found and where, instead of asking. Talk to the user in their language and
in plain words: they may never have seen this skill, and may not be a developer.

Never open or print an environment file (`.env` and its variants), a key or a token. When you must know
which variables the app needs, read `.env.example` or the documentation.

The settings are explained in [SETTINGS.md](SETTINGS.md): read it now. If `.prgo/config.json` exists,
this is a change: show the current settings in plain words, ask what to change, and take only the steps
that touches, then step 6.

Start by telling the user, in three sentences, what Prgo does (it builds an issue on its own, tests it in
a browser, and opens a draft pull request that they review), what this setup produces (one settings file),
and that nothing is written before step 6.

## 1. The project

Read the README, `CLAUDE.md` or `AGENTS.md`, the package files, the CI workflows and the git remote.

Say back in a few lines: what it is; what it is written in; whether people use it in a browser, through
commands, or as a library; the branch that new work starts from (what recent pull requests merged into,
otherwise the default branch); and where it is hosted.

A pull request needs GitHub. If the remote is elsewhere, say that Prgo cannot work here yet, and end.

Ask: "Is this right, and is `<branch>` where new work starts from?"

## 2. The checks

These are the commands that decide whether the work is good, so this step matters most. Find how to
install the dependencies, run all the tests, and run the linter and the type checker where there are any.
What CI runs is the best guide. Leave out what needs the network, a deployed service, or changes files:
use the form of a formatter or linter that only checks.

Then **run them**, install first, and see each one pass. This leaves only ordinary build files behind.
When one fails, read why. A missing service or tool goes in the install command. Tests that are really
broken must be fixed or left out by the user's choice, never by yours.

A project without tests can still use Prgo, with less to prove its work. Say so plainly and recommend
starting with the tests.

Show a table of the checks: name, command, seconds, result. Name what you left out and why.

Ask: "Shall these decide whether the work is good?"

## 3. The app

A run uses the finished feature the way a person would, and takes screenshots. Find out, by reading and by
trying:

- how to start the app on this machine, its address, and which page answers when it is up;
- what must happen first: a build, a database, sample data. One command that can run again and again;
- which test users exist, one per role that matters, and what a login looks like.

**Start it, open it in a browser, and look at the page.** `python3 "${CLAUDE_SKILL_DIR}/../prgo/prgo.py" browser`
prints the two lines that launch a browser here. Log in with one test user. Then stop what you started.
Show the user the screenshot when this session can send files, otherwise say what you saw.

The logins go into a file that is committed. Accept invented users of a local database only: when the
user gives you a real account or a real password, refuse it and offer to create a test user in the sample
data. The address must be this machine, never a deployed site.

For a library or a command line tool there is no browser: agree instead which commands or calls a person
would try first.

Ask: "Is this how you start it and log in when you try something yourself?"

## 4. The rules

Propose these in one table, marking each as *found*, *default* or *my guess*:

- **Written rules** the reviewers hold the work against: `CLAUDE.md`, `CONTRIBUTING.md`, a style guide;
  and the documents that explain the project's words and decisions.
- **Files a run may never change**, on top of Prgo's own list: deploy files, infrastructure, the test
  setup every test relies on, licences, generated files.
- **How the pull request opens**: as a draft always, which is the default, or ready for review when the
  run ends clean. One with open points is always a draft.
- **How thorough**: `full`, up to 7 rounds of review, or `lite`, up to 4 and smaller models. Recommend
  `full`, and say that any run can use `--lite`. A small change starts about
  ten agents, a large one many more, and all of them count towards the plan's limits.

Then check the base branch: `gh api repos/<owner>/<name>/rules/branches/<branch>`, and
`gh api repos/<owner>/<name>/branches/<branch>` for its `protected` field. When nothing protects it, say
so and recommend a rule on GitHub that asks for a pull request. Prgo's own push cannot touch that branch,
but an agent on this machine holds the same access as the user, and only GitHub can refuse it.

Ask: "Anything to change? The guesses are the ones to check."

## 5. Where it runs

Explain the choice in two or three lines:

- **In the cloud**, which is what Prgo is made for: each run has its own machine at Anthropic, paid by
  the user's Claude plan. Several runs go side by side, and the computer can be off.
- **On this computer**: nothing to prepare, but the computer stays on, and the agents work unattended
  with the user's own access to files and accounts.

Ask: "Cloud, this computer, or both? I recommend the cloud."

For the cloud, read [CLOUD.md](CLOUD.md) when you prepare step 6.

## 6. Write and prove it

Say in one line each what will be written, and ask for their yes. On it, write:

- `.prgo/config.json`, following [SETTINGS.md](SETTINGS.md);
- for the cloud, whatever [CLOUD.md](CLOUD.md) says this project needs.

Then prove it. The script installs, runs every check, starts the app and opens it in the browser, with the
settings as they are in the file:

```bash
python3 "${CLAUDE_SKILL_DIR}/../prgo/prgo.py" check --try --wait 540
```

Set the Bash tool's timeout to 600000. On `PRGO-RUNNING`, run it again. On `failed`, correct the settings
and try again: this step is done only when it says `PRGO-CHECK ok`. If it notes that `git status` is not
empty beyond the files you wrote, tell the user what to add to `.gitignore`: a run starts only from a clean
checkout.

## 7. What happens next

Finish with, in this order:

1. what was written, and that the user commits and pushes it, so that a run finds it: with the
   `.claude/skills` and `.agents/skills` folders of Prgo, where it was installed in the project;
2. for the cloud, the steps of [CLOUD.md](CLOUD.md) that only they can do, with the exact values;
3. how to start: an issue with what to build, how it should behave and how they would check it, then
   `/prgo <number>` in a new session. As a plugin the command is `/prgo:prgo`;
4. a suggestion for the first one: a small, visible change. Offer to write that issue's text with them.

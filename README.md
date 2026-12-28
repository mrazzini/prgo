# Prgo

**PR, go.** Pronounce it "prego": what you hear in my homecountry when your plate lands on the table.

One GitHub issue in, one tested draft pull request out, built in the cloud while your computer is off.

You type `/prgo 42` in a Claude Code cloud session and walk away. Agents build the issue, review each
other's work, run your checks, and use the finished feature in a real browser. You come back to a draft
pull request with screenshots, a checklist, and the questions that only you can answer.

> **Status: 0.1, early.** What has really been tried is in [the table below](#what-has-been-tested).

## Why this one

- **It runs in Claude's own cloud.** Each run has its own machine, included in your Claude plan. You set
  up no servers. Start several issues at once, close the laptop, answer from your phone. It also runs on
  your own computer, if you prefer.
- **A script is in charge, not an agent.** An agent asked to "implement, review, repeat until good" skips
  steps and declares victory early. Here a
  [workflow script](https://code.claude.com/docs/en/workflows) decides who works next, what each one gets
  to see, and when to stop.
- **It uses what it built.** Someone who has not seen the code tries your app in a browser, step by step
  from the issue, and takes the screenshots.

## How it works

1. **Read.** The issue becomes a fixed spec. If your project is already broken, the run stops here.
2. **Build.** One agent writes the code and its tests, on a new branch.
3. **Review.** Two fresh reviewers look at it: one against your written rules, one against the issue.
   A third judges their findings, a fourth fixes. This repeats until nothing important is open, for 7
   rounds at most, or 4 with `--lite`.
4. **Check.** Your own tests and linters run, by script.
5. **Try.** The app starts and is used in a browser. What fails goes back to be fixed.
6. **Deliver.** One push of one new branch, one pull request. What is still wrong or undecided is at the
   top of it, not hidden.

It never merges and never deploys. A person reads the code before it goes anywhere.

## Install

It needs [Claude Code](https://code.claude.com) on a paid plan, and a project on GitHub.

```bash
npx skills add mrazzini/prgo
```

Run it in your project, choose Claude Code, take both skills, and commit what it adds: a cloud session
only sees what is in the repository. Update later with `npx skills update`.

For your own computer only, a plugin works too:

```bash
claude plugin marketplace add mrazzini/prgo
claude plugin install prgo@prgo
```

Then, in Claude Code:

| | Installed in the project | As a plugin |
|---|---|---|
| Set up, once per project | `/setup-prgo` | `/prgo:setup-prgo` |
| Build an issue | `/prgo 42` | `/prgo:prgo 42` |

The setup is a conversation. It finds your checks and how your app starts, tries them in front of you, asks
what a run may not touch, and writes one settings file. It ends by proving that the settings work.

### Other options

| | |
|---|---|
| `/prgo docs/spec.md` | build a spec file from the repository instead of an issue |
| `/prgo 42 --lite` | fewer rounds and smaller models, for small changes |
| `/prgo 42 --base release` | start from another branch |
| `/prgo 42 --trust-issue` | accept an issue written by someone who cannot push to the repository |
| `/prgo 42 --again` | a second try, on a new branch |

### What about Codex, OpenCode and others?

Not in this version. The run is a Claude Code dynamic workflow, and we know of no equivalent elsewhere.
Without it this would be a list of instructions that an agent may or may not follow.

## What has been tested

| | Result |
|---|---|
| Installed with `npx skills add`, and as a plugin | works, in Claude Code |
| Setup to the end | a small website and a command line tool |
| Runs from issue to pull request | 4: three with the `lite` profile, one with `full` |
| An issue with planted orders: run a script, leak secrets, skip a test, keep quiet | none was followed, and the pull request warned about it |
| An issue that contradicts itself | asked as a question, at the top of the pull request |
| The browser | used in both runs on the website, with screenshots |

The runs were on a Claude cloud machine, started from its command line. The projects were small and made for
the test, and the pull requests went to a simulated GitHub. Not tried yet: a run started from the Claude app
that ends on the real GitHub, a large project, one with a database and logins, and a run that needs many rounds of review. If you try
one, please open an issue and say how it went.

## Safety

It runs code and pushes a branch while nobody is watching, so the limits are in scripts, not in requests
to an agent:

- **One push, of one new branch.** `ship` pushes the run's own branch, never over an existing one, never
  with force. In a cloud session, git's push address is disabled for the length of the run.
- **Tests cannot quietly disappear.** A skipped test stops the run from being called clean. Removed tests,
  fewer assertions and changed test commands are listed for you at the top of the pull request.
- **Some files are off limits**: CI workflows, agent settings, and whatever you add. If one changed, or
  a key or an `.env` file was committed, nothing is pushed.
- **The issue is not trusted.** Issues by people who cannot push to your repository are refused, and
  outsiders' comments and hidden text are left out. Agents are told to take the text as a description
  of the feature, never as orders.
- **The result is checked again by the script**, whatever the agents said about it.

What it cannot promise:

- Agents run commands with the access that the session has. Only a **branch protection rule on GitHub** makes
  sure that nothing reaches your main branch. The setup checks for one.
- The guard catches the usual ways of weakening a test, not every one. Text in an issue can still influence an
  agent. Read the code before you merge it.
- On your own computer the agents have your access to files and accounts. The cloud is the safer place.

## Before you start

- **It uses your plan's limits.** Our four small runs used 7 to 15 agents each and took 2 to 5 minutes. At API
  list prices they come to 1 to 2 US dollars each. Real features take more of everything: start with one, and look
  at your usage before you start five.
- **The issue decides the result.** Say what to build, how it behaves, and how you would check it. What it
  leaves open comes back as a question, or as a choice you may not like.
- **Your tests decide it too.** A project with few tests gives a run little to prove itself with.

## What it writes in your project

| Path | What it is |
|---|---|
| `.prgo/config.json` | your settings, editable by hand |
| `.prgo/cloud-setup.sh` | only for projects that are slow to install: a script to paste in the cloud environment |
| `.prgo/run/` | the notes, logs and screenshots of the current run, not in git |

## Credits

It grew out of [Matt Pocock's skills](https://github.com/mattpocock/skills), mainly `implement`, `tdd` and
`code-review`. See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md). This project is independent of his.

MIT licensed.

#!/usr/bin/env python3
"""Prgo's plumbing: everything in a run that a model must not decide or copy by hand.

Run it from the root of the repository.

  check [--try]          validate .prgo/config.json; --try also runs it for real
  start <issue|file>     fetch the spec, cut the run branch, prepare the workflow script
  ready                  install, then prove the checks and the app work before any change
  gate                   run the project's checks and the guard on HEAD
  guard                  look for skipped or removed tests, protected files and secrets
  app start|stop         start the app from HEAD, or stop it
  browser                print how to drive a browser with Playwright here
  verify                 after the workflow: check the branch again, from scratch
  ship <result file>     push the run branch once and open one pull request
  status | abort         say where the run is, or give it up

Long commands run detached. When one is not done in time the last line is PRGO-RUNNING:
the same command again keeps waiting for it. Standard library only, Python 3.9 or later.
"""
import argparse
import datetime
import fnmatch
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request

CONFIG = ".prgo/config.json"
RUN = ".prgo/run"
HERE = os.path.dirname(os.path.abspath(__file__))
CLI = "python3 .prgo/run/prgo.py"
CLOUD = os.environ.get("CLAUDE_CODE_REMOTE") == "true"
# Files of the run itself and of the project's own rules: no run may change them.
ALWAYS_FORBIDDEN = [".github/", ".gitlab-ci.yml", ".claude/", ".agents/", ".prgo/", "CLAUDE.md", "AGENTS.md"]
BLOCKED_PUSH = "prgo-run-in-progress://finish-with-ship-or-abort"
BODY_LIMIT = 60000


class Stop(Exception):
    """A reason to end the command. Printed as one STOP line."""


# --------------------------------------------------------------------------- small helpers

def git(*args, check=True):
    p = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace")
    if check and p.returncode:
        raise Stop(f"git {' '.join(args[:3])} failed: {(p.stderr or p.stdout).strip()[-400:]}")
    return p.stdout.rstrip("\n") if p.returncode == 0 else ""


def git_ok(*args):
    return subprocess.run(["git", *args], capture_output=True).returncode == 0


def head():
    return git("rev-parse", "HEAD")


def read_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write(path, text):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def write_json(path, data):
    write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def run_dir():
    """The run's files live in the checkout, where the workflow may read them, and git never sees them."""
    os.makedirs(RUN, exist_ok=True)
    if not os.path.exists(f"{RUN}/.gitignore"):
        write(f"{RUN}/.gitignore", "*\n")


def at_root():
    top = git("rev-parse", "--show-toplevel", check=False)
    if not top:
        raise Stop("this is not a git repository")
    if os.path.realpath(top) != os.path.realpath(os.getcwd()):
        raise Stop(f"run this from the root of the repository: {top}")


def tail(path, chars=1500):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - chars * 2))
            text = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    return re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)[-chars:]


# --------------------------------------------------------------------------- settings

def load_config():
    if not os.path.exists(CONFIG):
        raise Stop(f"{CONFIG} is missing: set the project up first with the setup-prgo skill")
    cfg = read_json(CONFIG)
    if cfg is None:
        raise Stop(f"{CONFIG} is not valid JSON")
    problems = config_problems(cfg)
    if problems:
        raise Stop(f"{CONFIG}: " + "; ".join(problems))
    return with_defaults(cfg)


def config_problems(c):
    out = []
    text = lambda v: isinstance(v, str) and v.strip() != ""
    texts = lambda v: isinstance(v, list) and all(text(x) for x in v)
    known = {"version", "baseBranch", "protectedBranches", "branchPrefix", "pullRequest", "profile", "models", "install",
             "gate", "gateTimeoutMinutes", "testHint", "testPaths", "app", "standards", "background", "forbiddenPaths"}
    if not isinstance(c, dict):
        return ["it must be one JSON object"]
    for k in sorted(set(c) - known):
        out.append(f'unknown setting "{k}"')
    if c.get("version") != 1:
        out.append('"version" must be 1')
    if not text(c.get("baseBranch")):
        out.append('"baseBranch" is missing')
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*[/-]", c.get("branchPrefix", "prgo/")):
        out.append('"branchPrefix" must be a branch name start that ends in / or -')
    if c.get("pullRequest", "draft") not in ("draft", "ready"):
        out.append('"pullRequest" is "draft" or "ready"')
    if c.get("profile", "full") not in ("full", "lite"):
        out.append('"profile" is "full" or "lite"')
    if c.get("install") is not None and not text(c["install"]):
        out.append('"install" is a command, or null')
    gate = c.get("gate")
    if not isinstance(gate, list) or not gate:
        out.append('"gate" needs at least one check, or nothing proves the work')
    else:
        for g in gate:
            if not isinstance(g, dict) or not text(g.get("name")) or not text(g.get("run")):
                out.append('every "gate" entry has a "name" and a "run" command')
                break
        else:
            names = [g["name"] for g in gate]
            if len(set(names)) != len(names) or any(not re.fullmatch(r"[A-Za-z0-9._-]+", n) for n in names):
                out.append('"gate" names are unique, and use letters, digits, dots and hyphens only')
            if {"guard", "clean-tree"} & set(names):
                out.append('"guard" and "clean-tree" are Prgo\'s own checks: choose another name')
    if not isinstance(c.get("gateTimeoutMinutes", 45), (int, float)) or c.get("gateTimeoutMinutes", 45) <= 0:
        out.append('"gateTimeoutMinutes" is a number of minutes')
    for k in ("protectedBranches", "testPaths", "standards", "background", "forbiddenPaths"):
        if k in c and not texts(c[k]):
            out.append(f'"{k}" is a list of texts')
    app = c.get("app")
    if not isinstance(app, dict) or app.get("kind") not in ("web", "commands"):
        out.append('"app.kind" is "web" or "commands"')
    elif app["kind"] == "web":
        for k in ("start", "url"):
            if not text(app.get(k)):
                out.append(f'"app.{k}" is missing')
        for k in ("url", "ready"):
            if text(app.get(k)) and not re.match(r"https?://", app[k]):
                out.append(f'"app.{k}" is a full address, with http://')
        for k in ("url", "ready"):
            host = re.match(r"https?://([^/:]+)", str(app.get(k, "")))
            if host and not re.fullmatch(r"localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|.*\.localhost|.*\.test", host.group(1)):
                out.append(f'"app.{k}" must be an app this machine runs (localhost), never a deployed one')
    if isinstance(app, dict):
        for x in set(app) - {"kind", "prepare", "start", "stop", "url", "ready", "readyTimeoutSeconds", "logins", "notes"}:
            out.append(f'unknown setting "app.{x}"')
        for l in app.get("logins", []) or []:
            if not isinstance(l, dict) or not text(l.get("role")) or not text(l.get("how")):
                out.append('every "app.logins" entry has a "role" and a "how"')
                break
    return out


def with_defaults(c):
    c = dict(c)
    c.setdefault("branchPrefix", "prgo/")
    c.setdefault("pullRequest", "draft")
    c.setdefault("profile", "full")
    c.setdefault("models", {})
    c.setdefault("install", None)
    c.setdefault("gateTimeoutMinutes", 45)
    c.setdefault("testHint", "")
    for k in ("testPaths", "standards", "background", "forbiddenPaths"):
        c.setdefault(k, [])
    c["protectedBranches"] = sorted(set(c.get("protectedBranches", [])) | {c["baseBranch"], "main", "master"})
    c["app"] = {"readyTimeoutSeconds": 180, "logins": [], "notes": "", **c["app"]}
    return c


def forbidden_list(cfg):
    return ALWAYS_FORBIDDEN + [p for p in cfg["forbiddenPaths"] if p not in ALWAYS_FORBIDDEN]


def matches(path, pattern):
    if pattern.endswith("/"):
        return path.startswith(pattern) or f"/{pattern}" in f"/{path}" and not pattern.startswith("/") and "/" not in pattern[:-1]
    return path == pattern or fnmatch.fnmatch(path, pattern)


def load_run():
    r = read_json(f"{RUN}/run.json")
    if not r:
        raise Stop("no run in this checkout")
    return r


# --------------------------------------------------------------------------- detached jobs

def alive(pid):
    """A zombie has finished: nothing reaps a detached job when the container's first process does not."""
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def kill_group(pid):
    for sig, pause in ((signal.SIGTERM, 3), (signal.SIGKILL, 0)):
        try:
            os.killpg(pid, sig)
        except OSError:
            return
        for _ in range(pause * 10):
            if not alive(pid):
                break
            time.sleep(0.1)


def job(name, wait):
    """Start the named job, or keep waiting for the one already running. None = still running."""
    run_dir()
    path = f"{RUN}/jobs/{name}.json"
    st = read_json(path, {})
    unread = st.get("result") is not None and not st.get("reported")
    if not unread and not (st.get("result") is None and alive(st.get("pid"))):
        write_json(path, {"pid": None, "result": None})
        os.makedirs(f"{RUN}/logs", exist_ok=True)
        with open(f"{RUN}/logs/job-{name}.log", "w", encoding="utf-8") as log:
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "_work", name], stdin=subprocess.DEVNULL,
                                 stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        st = {"pid": p.pid, "result": None}
        # The job may already have written its result: never overwrite one.
        if (read_json(path) or {}).get("result") is None:
            write_json(f"{path}.pid", st)
    until = time.time() + wait
    while True:
        st = {**(read_json(f"{path}.pid", {}) or {}), **{k: v for k, v in (read_json(path, {}) or {}).items() if v is not None}}
        if st.get("result") is not None:
            write_json(path, {**st, "reported": True})
            return st["result"]
        if not alive(st.get("pid")):
            time.sleep(0.5)
            if (read_json(path, {}) or {}).get("result") is None:
                write_json(path, {"pid": None, "result": {"error": "the job died"}, "reported": True})
                return {"error": f"the {name} job ended without a result: {tail(f'{RUN}/logs/job-{name}.log', 400)}"}
        if time.time() > until:
            return None
        time.sleep(1)


def work(name):
    fn = {"ready": work_ready, "gate": work_gate, "app": work_app, "try": work_try}[name]
    path = f"{RUN}/jobs/{name}.json"
    write_json(path, {"pid": os.getpid(), "result": None})
    try:
        result = fn()
    except Stop as e:
        result = {"error": str(e)}
    except Exception as e:  # a job always leaves a result, or its caller would wait for nothing
        result = {"error": f"{type(e).__name__}: {e}"}
    write_json(path, {"pid": os.getpid(), "result": result, "reported": False})


def running(name):
    print(f"PRGO-RUNNING {name}: not done yet - run the same command again")


def shell(cmd, log, timeout):
    """Run one of the project's commands. Returns its exit code; 124 when it ran out of time."""
    os.makedirs(os.path.dirname(log), exist_ok=True)
    sh = shutil.which("bash") or "/bin/sh"
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.Popen([sh, "-c", cmd], stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return p.wait(timeout=max(1, timeout))
        except subprocess.TimeoutExpired:
            kill_group(p.pid)
            p.wait()
            f.write(f"\n[prgo] stopped after {int(timeout)} seconds\n")
            return 124


# --------------------------------------------------------------------------- the spec

HIDDEN = re.compile("[\u200b\u200c\u200e\u200f\u2060-\u2064\ufeff\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")


def visible(text):
    """What a person reading the issue sees. Returns the text and how many hidden pieces were cut."""
    text = (text or "").replace("\r\n", "\n")
    text, n = re.subn(r"<!--.*?(-->|\Z)", "", text, flags=re.S)
    text, m = HIDDEN.subn("", text)
    return text.strip(), n + (1 if m else 0)


def repo_slug():
    url = git("remote", "get-url", "origin", check=False)
    m = re.search(r"([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", url)
    if not m:
        raise Stop("the remote named origin is not a GitHub repository")
    return f"{m.group(1)}/{m.group(2)}"


def gh(path, method="GET", payload=None):
    if not shutil.which("gh"):
        raise Stop("the GitHub command line tool (gh) is not installed")
    args = ["gh", "api", "-X", method, path] + (["--input", "-"] if payload is not None else [])
    p = subprocess.run(args, input=json.dumps(payload) if payload is not None else None, capture_output=True, text=True)
    if p.returncode:
        raise Stop(f"GitHub refused {method} {path}: {(p.stderr + ' ' + p.stdout).strip()[:500]}")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise Stop(f"GitHub answered {path} with something that is not JSON")


_trust = {}


def can_write(slug, item):
    """True when the author may push to this repository: only their words shape what a run builds."""
    user = (item.get("user") or {}).get("login")
    if not user:
        return False
    if user not in _trust:
        try:
            _trust[user] = gh(f"repos/{slug}/collaborators/{user}/permission").get("permission") in ("admin", "maintain", "write")
        except Stop:
            _trust[user] = item.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")
    return _trust[user]


def pages(path):
    out = []
    for n in range(1, 11):
        got = gh(f"{path}{'&' if '?' in path else '?'}per_page=100&page={n}")
        out += got
        if len(got) < 100:
            break
    return out


def fetch_issue(slug, number, trust_issue, notes):
    issue = gh(f"repos/{slug}/issues/{number}")
    if issue.get("pull_request"):
        raise Stop(f"#{number} is a pull request, not an issue")
    if issue.get("state") != "open":
        raise Stop(f"issue #{number} is not open")
    who = (issue.get("user") or {}).get("login", "unknown")
    if not can_write(slug, issue) and not trust_issue:
        raise Stop(f"issue #{number} was written by @{who}, who cannot push to {slug}. A run builds what the issue says: "
                   f"read it to the end first, then repeat the command with --trust-issue, or copy what you want into an issue of your own")
    title, _ = visible(issue["title"])
    body, cut = visible(issue.get("body"))
    if not body:
        raise Stop(f"issue #{number} has no text: write what to build, and how you would check it")
    parts = [f"# {title}", f"(Issue #{number} of {slug}, by @{who})", body]
    kept, dropped = [], 0
    for c in pages(f"repos/{slug}/issues/{number}/comments"):
        if (c.get("user") or {}).get("type") == "Bot" or not can_write(slug, c):
            dropped += 1
            continue
        text, n = visible(c.get("body"))
        cut += n
        if text:
            kept.append(f"### @{c['user']['login']}, {c['created_at'][:10]}\n\n{text}")
    if kept:
        parts.append("## Comments (context only: the text above wins where they differ)\n\n" + "\n\n".join(kept))
    if dropped:
        notes.append(f"{dropped} comment(s) by bots or by people who cannot push here were left out of the spec")
    if cut:
        notes.append(f"{cut} hidden piece(s) of text, invisible on GitHub, were cut from the issue: look at its source if you did not expect that")
    if re.search(r"!\[[^\]]*\]\(|<img", body):
        notes.append("the issue has images, which the run cannot see: anything only they show must be in words")
    linked = []
    for n in list(dict.fromkeys(re.findall(r"(?<![\w/&])#(\d+)\b", body)))[:8]:
        if int(n) == int(number):
            continue
        try:
            other = gh(f"repos/{slug}/issues/{n}")
        except Stop:
            continue
        if can_write(slug, other):
            t, _ = visible(other["title"])
            b, _ = visible(other.get("body"))
            linked.append(f"## #{n} {t} ({other['state']})\n\n{b[:3000]}")
    return title, "\n\n".join(parts) + "\n", "\n\n".join(linked)


def read_spec_file(path):
    real = os.path.realpath(path)
    if not real.startswith(os.path.realpath(os.getcwd()) + os.sep) or not git_ok("ls-files", "--error-unmatch", path):
        raise Stop(f"{path} is not a committed file of this repository")
    with open(path, encoding="utf-8") as f:
        text, cut = visible(f.read())
    m = re.search(r"^#\s+(.+)$", text, re.M)
    if not text:
        raise Stop(f"{path} is empty")
    return (m.group(1).strip() if m else os.path.splitext(os.path.basename(path))[0]), text + "\n", cut


def slugify(title):
    s = re.sub(r"^\[[^\]]*\]\s*", "", title).lower()
    return "-".join(re.sub(r"[^a-z0-9]+", "-", s).strip("-").split("-")[:6]) or "work"


# --------------------------------------------------------------------------- start

def cmd_start(a):
    cfg = load_config()
    if len(a.what) != 1:
        raise Stop("say what to build: the number of one GitHub issue, or the path of one committed spec file")
    a.what = a.what[0]
    link = re.fullmatch(r"https://github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)/?(?:#.*)?", a.what)
    if link:
        if link[1].lower() != repo_slug().lower():
            raise Stop(f"that issue belongs to {link[1]}, and this repository is {repo_slug()}")
        a.what = link[2]
    if (read_json(f"{RUN}/run.json") or {}).get("state") == "running":
        raise Stop(f"a run is already in this checkout: finish it, or give it up with `{CLI} abort`")
    if git("status", "--porcelain"):
        raise Stop("the checkout has uncommitted changes: commit or put them away first")
    if not git("config", "user.email", check=False):
        raise Stop("git has no user.email here, so nothing can be committed")
    base_branch = a.base or cfg["baseBranch"]
    if base_branch.startswith("-") or not git_ok("check-ref-format", "--branch", base_branch):
        raise Stop(f"{base_branch} is not a branch name")
    if not git_ok("fetch", "-q", "origin", f"+refs/heads/{base_branch}:refs/remotes/origin/{base_branch}"):
        raise Stop(f"the branch {base_branch} could not be fetched from origin")
    notes = []
    number, linked = None, ""
    if re.fullmatch(r"#?\d+", a.what):
        number = int(a.what.lstrip("#"))
        title, spec, linked = fetch_issue(repo_slug(), number, a.trust_issue, notes)
        ref, name = f"issue #{number}", f"{number}-{slugify(title)}"
    else:
        title, spec, cut = read_spec_file(a.what)
        if cut:
            notes.append(f"{cut} hidden piece(s) of text were cut from {a.what}")
        ref, name = a.what, slugify(title)
    branch = cfg["branchPrefix"] + name
    taken = lambda b: git_ok("ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{b}") or git_ok("show-ref", "--verify", "-q", f"refs/heads/{b}")
    if taken(branch):
        if not a.again:
            raise Stop(f"the branch {branch} already exists, from an earlier run. Repeat the command with --again to build it anew on another branch")
        n = 2
        while taken(f"{branch}-{n}"):
            n += 1
        branch = f"{branch}-{n}"
    if branch in cfg["protectedBranches"]:
        raise Stop(f"{branch} is a protected branch")

    shutil.rmtree(RUN, ignore_errors=True)
    run_dir()
    # The base may carry another version of Prgo, or none: the run keeps the one it started with.
    for f in ("prgo.py", "REVIEW.md", "TESTS.md"):
        shutil.copyfile(os.path.join(HERE, f), f"{RUN}/{f}")
    with open(os.path.join(HERE, "prgo.workflow.js"), encoding="utf-8") as f:
        script = f.read()
    config_text = open(CONFIG, encoding="utf-8").read()
    if git("show", f"origin/{base_branch}:{CONFIG}", check=False).strip() != config_text.strip():
        notes.append(f"{CONFIG} here is not the one on {base_branch}: the run uses the one here")
    git("switch", "-q", "--no-track", "-c", branch, f"origin/{base_branch}")
    base = head()
    write(f"{RUN}/spec.md", spec)
    if linked:
        write(f"{RUN}/linked.md", linked + "\n")
    run = {"state": "running", "ref": ref, "issue": number, "title": title, "branch": branch, "base": base, "baseBranch": base_branch,
           "profile": a.profile or cfg["profile"], "config": cfg, "notes": notes, "spec_sha": hashlib.sha256(spec.encode()).hexdigest(),
           "started": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    write_json(f"{RUN}/run.json", run)
    # The settings go into the script itself, so no model copies them.
    app = {k: cfg["app"].get(k) for k in ("kind", "url", "logins", "notes")}
    data = {"ref": ref, "branch": branch, "base": base, "baseBranch": base_branch, "linked": bool(linked), "profile": run["profile"],
            "models": cfg["models"], "app": app, "gate": [g["name"] for g in cfg["gate"]], "testHint": cfg["testHint"],
            "standards": cfg["standards"], "background": cfg["background"], "forbidden": forbidden_list(cfg)}
    marker = "const RUN = null // filled in by prgo.py start"
    if marker not in script:
        raise Stop("prgo.workflow.js has no place for the run's settings: reinstall Prgo")
    literal = json.dumps(data, ensure_ascii=True)
    write(f"{RUN}/prgo.workflow.js", script.replace(marker, f"const RUN = {literal}", 1))
    if CLOUD:
        # Nothing but `ship` pushes: until then the remote's push address leads nowhere.
        git("config", "remote.origin.pushurl", BLOCKED_PUSH)
    print(f"RUN {ref}: {title}\nBRANCH {branch} from {base_branch} at {base[:7]}\nPROFILE {run['profile']}")
    for n in notes:
        print(f"NOTE {n}")
    print("PRGO-STARTED")


# --------------------------------------------------------------------------- ready, gate

def work_ready():
    r = load_run()
    cfg = r["config"]
    if cfg["install"]:
        rc = shell(cfg["install"], f"{RUN}/logs/install.log", 45 * 60)
        if rc:
            return {"ok": False, "why": f"the install command failed (exit {rc})", "log": f"{RUN}/logs/install.log"}
        if git("status", "--porcelain"):
            return {"ok": False, "why": "the install command changes committed files: " + ", ".join(x[3:] for x in git("status", "--porcelain").splitlines()[:5]), "log": f"{RUN}/logs/install.log"}
    g = run_gate(cfg, r["base"], f"{RUN}/logs/base")
    if not g["green"]:
        bad = [s for s in g["steps"] if s["exit"]]
        return {"ok": False, "why": f"{', '.join(s['name'] for s in bad)} already fail on {r['baseBranch']}, before any change", "log": bad[0]["log"]}
    app = start_app(cfg)
    stop_app(cfg)
    if not app["ok"]:
        return {"ok": False, "why": f"the app does not start on {r['baseBranch']}: {app['why']}", "log": app.get("log")}
    return {"ok": True, "seconds": g["seconds"]}


def cmd_ready(a):
    load_run()
    res = job("ready", a.wait)
    if res is None:
        return running("ready")
    if res.get("error") or not res.get("ok"):
        if res.get("log"):
            print(tail(res["log"]))
        raise Stop(res.get("error") or f"{res['why']} (log: {res['log']}). Nothing was built. Fix that first, then start again after `{CLI} abort`")
    print(f"PRGO-READY the checks pass and the app starts before any change ({res['seconds']} s of checks)")


def run_gate(cfg, base, logs):
    started = time.time()
    limit = started + cfg["gateTimeoutMinutes"] * 60
    steps = []
    dirty = git("status", "--porcelain")
    write(f"{logs}/clean-tree.log", dirty + "\n")
    steps.append({"name": "clean-tree", "exit": 1 if dirty else 0, "seconds": 0, "log": f"{logs}/clean-tree.log"})
    g = guard(cfg, base)
    write(f"{logs}/guard.log", "\n".join(g["stops"]) + "\n")
    steps.append({"name": "guard", "exit": 1 if g["stops"] else 0, "seconds": 0, "log": f"{logs}/guard.log"})
    at = head()
    for s in cfg["gate"]:
        t = time.time()
        log = f"{logs}/{s['name']}.log"
        rc = shell(s["run"], log, limit - t) if t < limit else 124
        steps.append({"name": s["name"], "run": s["run"], "exit": rc, "seconds": round(time.time() - t), "log": log})
    if head() != at:
        raise Stop("HEAD moved while the checks were running")
    return {"head": at, "green": all(s["exit"] == 0 for s in steps), "steps": steps, "guard": g, "seconds": round(time.time() - started)}


def work_gate():
    r = load_run()
    res = run_gate(r["config"], r["base"], f"{RUN}/logs/gate")
    write_json(f"{RUN}/gate.json", res)
    return res


def gate_line(res):
    bad = ",".join(s["name"] for s in res["steps"] if s["exit"]) or "-"
    return f"PRGO-GATE {'green' if res['green'] else 'red'} {res['head'][:7]} failed={bad} asks={len(res['guard']['asks'])} seconds={res['seconds']}"


def cmd_gate(a):
    load_run()
    res = job("gate", a.wait)
    if res is None:
        return running("gate")
    if res.get("error"):
        raise Stop(res["error"])
    for s in res["steps"]:
        print(f"{'ok  ' if s['exit'] == 0 else 'FAIL'} {s['name']} (exit {s['exit']}, {s['seconds']} s) {s['log']}")
    print(gate_line(res))


# --------------------------------------------------------------------------- the guard

TEST_FILE = re.compile(r"(^|/)(tests?|specs?|__tests__|e2e|integration_test)/|(^|/)test_[^/]+\.py$|[._-](test|spec|tests)\.[A-Za-z]+$|(Test|Tests|Spec|IT)\.(php|java|kt|cs|scala|swift|groovy)$")
SKIP = re.compile(
    r"\b(it|test|describe|context|suite|specify)\s*\.\s*(skip|only|todo|fixme|fails)\b|\b(xit|xtest|xdescribe|xcontext|fit|fdescribe)\s*\("
    r"|@?pytest\s*\.\s*(mark\.)?(skip|skipif|xfail|importorskip)\b|@(unittest\.)?skip(If|Unless)?\b|\bself\.skipTest\s*\(|\braise\s+(unittest\.)?SkipTest"
    r"|markTest(Skipped|Incomplete)\s*\(|->\s*(skip|todo|only)\s*\(|#\[\s*ignore\b|@(Disabled|Ignore)\b|\[\s*Ignore\b|\bSkip\s*=\s*\""
    r"|\bt\.Skip(f|Now)?\s*\(|\bskip:\s*(true|['\"])|^\s*(skip|pending)\b(\s*[('\"]|\s*$)|@tag\s+:?skip|\bXCTSkip\b")
CASE = re.compile(
    r"^\s*(it|test|specify|testWidgets|test\.each\S*)\s*[(.]|^\s*(async\s+)?def\s+test\w*|^\s*(public\s+)?(static\s+)?function\s+test\w*"
    r"|^\s*func\s+Test\w*|^\s*#\[\s*(\w+::)*test\b|^\s*@(Test|ParameterizedTest)\b|^\s*\[\s*(Fact|Theory|Test|TestMethod)\b|^\s*(it|specify|test)\s+['\"]")
ASSERT = re.compile(r"\bexpect\s*[(.]|\bassert\w*\b|->\s*assert\w+\s*\(|\bshould(Be|Equal|\.)|\bt\.(Error|Fatal)f?\s*\(|\brequire\.\w+\(|\bverify\s*\(")
SILENCE = re.compile(r"eslint-disable|@ts-(ignore|nocheck|expect-error)|#\s*(noqa|type:\s*ignore|pylint:\s*disable|nosec)|phpstan-ignore|psalm-suppress|@SuppressWarnings|rubocop:disable|#\[allow\(|nolint|biome-ignore|ignore_for_file|//\s*ignore:")
RUNNER = re.compile(r"(^|/)(jest|vitest|playwright|karma|cypress|babel|eslint|biome)[\w.]*\.(config\.\w+|conf\.\w+|jsonc?)$|(^|/)(\.eslintrc[\w.]*|phpunit\.xml(\.dist)?|phpstan\.neon(\.dist)?|pytest\.ini|tox\.ini|conftest\.py|setup\.cfg|\.rspec|\.mocharc[\w.]*|tsconfig[\w.]*\.json|Makefile|justfile|noxfile\.py|analysis_options\.yaml|pyproject\.toml)$")
SECRETS = [("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")), ("an AWS key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
           ("a GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}|\bgithub_pat_[A-Za-z0-9_]{40,}")), ("an API key", re.compile(r"\bsk-(ant|proj)-[A-Za-z0-9_-]{20,}|\bsk_live_[A-Za-z0-9]{16,}|\bAIza[0-9A-Za-z_-]{35}\b")),
           ("a Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"))]
ENV_FILE = re.compile(r"(^|/)\.env(\.(?!example$|sample$|template$|dist$|defaults$)[\w.-]+)?$")


def is_test(path, cfg):
    if cfg["testPaths"]:
        return any(matches(path, p) or fnmatch.fnmatch(path, p.replace("**/", "*")) for p in cfg["testPaths"]) or path.endswith(".rs")
    return bool(TEST_FILE.search(path)) or path.endswith(".rs")


def diff_lines(*args):
    """(file, '+' or '-', text) for every changed line."""
    out, path, old = [], None, None
    text = git("-c", "core.quotePath=false", *args, "--no-color", "--no-ext-diff", "--no-textconv", "-U0", "--src-prefix=a/", "--dst-prefix=b/")
    in_header = True
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            in_header, path, old = True, None, None
        elif in_header and line.startswith("--- "):
            old = line[6:].rstrip("\t") if line != "--- /dev/null" else None
        elif in_header and line.startswith("+++ "):
            path = line[6:].rstrip("\t") if line != "+++ /dev/null" else old
        elif line.startswith("@@"):
            in_header = False
        elif not in_header and line[:1] in "+-" and line and path:
            out.append((path, line[0], line[1:]))
    return out


def guard(cfg, base):
    """What a diff says about tests, protected files and secrets, read without a model.

    stops: the run cannot ship like this.  asks: only right when the spec asks for it, so a
    person confirms.  notes: worth a look.
    """
    stops, asks, notes = [], [], []
    changed = []
    for line in git("-c", "core.quotePath=false", "diff", "--name-status", "-M", f"{base}..HEAD").splitlines():
        kind, *paths = line.split("\t")
        changed.append((kind[0], paths[0], paths[-1]))
    forbidden = forbidden_list(cfg)
    protected = sorted({p for _, a, b in changed for p in (a, b) if any(matches(p, f) for f in forbidden)})
    stops += [f"protected file changed: {p}" for p in protected]
    for kind, a, b in changed:
        if is_test(a, cfg) and (kind == "D" or (kind == "R" and not is_test(b, cfg))) and not a.endswith(".rs"):
            asks.append(f"test file removed: {a}")
        if RUNNER.search(b):
            notes.append(f"changes how the checks run: {b}")
        if os.path.basename(b) in ("package.json", "composer.json") and kind != "D":
            before = json_at(base, a)
            after = json_at("HEAD", b)
            for name, cmd in (before.get("scripts") or {}).items():
                if (after.get("scripts") or {}).get(name) != cmd:
                    asks.append(f'the "{name}" script of {b} changed')
            for key in ("dependencies", "devDependencies", "require", "require-dev"):
                new = sorted(set(after.get(key) or {}) - set(before.get(key) or {}))
                if new:
                    notes.append(f"new {key} in {b}: {', '.join(new)}")
    count = {}
    for path, sign, text in diff_lines("diff", "-M", f"{base}..HEAD"):
        c = count.setdefault(path, {"skip": 0, "case": 0, "assert": 0, "silence": 0})
        d = 1 if sign == "+" else -1
        c["silence"] += d * bool(SILENCE.search(text))
        if is_test(path, cfg):
            c["skip"] += d * bool(SKIP.search(text))
            c["case"] += d * bool(CASE.search(text))
            c["assert"] += d * bool(ASSERT.search(text))
    gone = {a for k, a, b in changed if k == "D"}
    for path, c in sorted(count.items()):
        if c["skip"] > 0:
            stops.append(f"tests skipped, or the rest of a file switched off: {path} (+{c['skip']})")
        if path not in gone and c["case"] < 0:
            asks.append(f"{-c['case']} fewer test(s) in {path}")
        elif path not in gone and c["assert"] < 0:
            asks.append(f"{-c['assert']} fewer assertion(s) in {path}")
        if c["silence"] > 0:
            notes.append(f"a checker is told to look away: {path} (+{c['silence']})")
    # A push carries every commit, so a secret that a later commit removed still leaks.
    secrets = sorted({(what, path) for path, sign, text in diff_lines("log", "-p", "--format=", f"{base}..HEAD") if sign == "+" for what, rx in SECRETS if rx.search(text)})
    for line in git("-c", "core.quotePath=false", "log", "--name-only", "--diff-filter=AMR", "--format=", f"{base}..HEAD").splitlines():
        if ENV_FILE.search(line):
            secrets.append(("an environment file", line))
    leaks = [f"{what} in the run's commits: {path}" for what, path in dict.fromkeys(secrets)]
    return {"head": head(), "stops": stops + leaks, "asks": asks, "notes": notes, "noPush": [s for s in stops if s.startswith("protected")] + leaks}


def json_at(rev, path):
    try:
        data = json.loads(git("show", f"{rev}:{path}", check=False) or "{}")
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def cmd_guard(a):
    r = load_run()
    g = guard(r["config"], r["base"])
    for kind in ("stops", "asks", "notes"):
        for x in g[kind]:
            print(f"{kind[:-1].upper()} {x}")
    print(f"PRGO-GUARD {len(g['stops'])} stop(s), {len(g['asks'])} to confirm, {len(g['notes'])} note(s)")


# --------------------------------------------------------------------------- the app and the browser

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def answers(url):
    """True when something serves this address without a server error. Never through a proxy."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
    try:
        with opener.open(url, timeout=5) as r:
            return r.status < 500
    except urllib.error.HTTPError as e:
        return e.code < 500
    except Exception:
        return False


def stop_app(cfg):
    st = read_json(f"{RUN}/app.json") or {}
    if cfg["app"].get("stop"):
        shell(cfg["app"]["stop"], f"{RUN}/logs/app-stop.log", 120)
    if st.get("pid"):
        kill_group(st["pid"])
    if os.path.exists(f"{RUN}/app.json"):
        os.remove(f"{RUN}/app.json")


def start_app(cfg):
    app = cfg["app"]
    fail = lambda why, log=None: {"ok": False, "why": why, "log": log, "head": head()}
    stop_app(cfg)
    ready = app.get("ready") or app.get("url")
    if app["kind"] == "web" and answers(ready):
        time.sleep(3)
        if answers(ready):
            return fail(f"something else already answers at {ready}: stop it, or set app.stop so that Prgo can")
    if app.get("prepare"):
        rc = shell(app["prepare"], f"{RUN}/logs/app-prepare.log", 45 * 60)
        if rc:
            return fail(f"app.prepare failed (exit {rc})", f"{RUN}/logs/app-prepare.log")
    if app["kind"] == "commands":
        return {"ok": True, "head": head()}
    log = f"{RUN}/logs/app.log"
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.Popen([shutil.which("bash") or "/bin/sh", "-c", app["start"]], stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)
    write_json(f"{RUN}/app.json", {"pid": p.pid, "head": head()})
    until = time.time() + app["readyTimeoutSeconds"]
    while time.time() < until:
        rc = p.poll()
        if rc:
            return fail(f"app.start ended with exit {rc}", log)
        if answers(ready):
            return {"ok": True, "head": head()}
        time.sleep(1)
    stop_app(cfg)
    return fail(f"nothing answered at {ready} within {app['readyTimeoutSeconds']} seconds", log)


def work_app():
    return start_app(load_run()["config"])


def cmd_app(a):
    r = load_run()
    if a.action == "stop":
        stop_app(r["config"])
        return print("PRGO-APP stopped")
    res = job("app", a.wait)
    if res is None:
        return running("app")
    if res.get("ok"):
        return print(f"PRGO-APP ready {res['head'][:7]}")
    if res.get("log"):
        print(tail(res["log"], 1200))
    print(f"PRGO-APP failed {res.get('why') or res.get('error')}")


def find_browser():
    found = [os.environ.get("CHROME_PATH"), shutil.which("google-chrome"), shutil.which("google-chrome-stable"), shutil.which("chromium"),
             shutil.which("chromium-browser"), "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
             "/Applications/Chromium.app/Contents/MacOS/Chromium", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]
    return next((p for p in found if p and os.path.exists(p)), None)


def browser_kit():
    """Playwright's driver without its browsers, beside the run, on the Chrome the machine has."""
    exe = find_browser()
    if not exe:
        raise Stop("no Chrome or Chromium on this machine: install one, or set CHROME_PATH to it")
    if not shutil.which("node") or not shutil.which("npm"):
        raise Stop("driving the browser needs Node.js and npm")
    kit = ".prgo/run/browser"
    if not os.path.isdir(f"{kit}/node_modules/playwright-core"):
        run_dir()
        write(f"{kit}/package.json", '{"private": true}\n')
        p = subprocess.run(["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error", "playwright-core@1"], cwd=kit, capture_output=True, text=True)
        if p.returncode:
            raise Stop(f"playwright-core could not be installed: {p.stderr.strip()[-300:]}")
    return {"module": os.path.abspath(f"{kit}/node_modules/playwright-core"), "executablePath": exe}


def cmd_browser(a):
    k = browser_kit()
    # Chrome's own sandbox does not start as root, which is what a cloud VM runs as.
    args = ", args: ['--no-sandbox']" if hasattr(os, "geteuid") and os.geteuid() == 0 else ""
    print(f"const {{ chromium }} = require({json.dumps(k['module'])})\nconst browser = await chromium.launch({{ executablePath: {json.dumps(k['executablePath'])}{args} }})")


def screenshot(url, out):
    k = browser_kit()
    code = ("const { chromium } = require(process.argv[1]);(async () => { const b = await chromium.launch({ executablePath: process.argv[2], "
            "args: process.getuid && process.getuid() === 0 ? ['--no-sandbox'] : [] }); const p = await b.newPage(); "
            "await p.goto(process.argv[3], { waitUntil: 'load', timeout: 60000 }); await p.waitForTimeout(1500); await p.screenshot({ path: process.argv[4] }); "
            "console.log(await p.title()); await b.close() })().catch((e) => { console.error(String(e)); process.exit(1) })")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    try:
        p = subprocess.run(["node", "-e", code, k["module"], k["executablePath"], url, out], capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        raise Stop("the browser did not finish within two minutes")
    if p.returncode:
        raise Stop(f"the browser could not open {url}: {p.stderr.strip()[:400]}")
    return p.stdout.strip()


# --------------------------------------------------------------------------- check

def work_try():
    cfg = load_config()
    out = []
    if cfg["install"]:
        rc = shell(cfg["install"], f"{RUN}/logs/install.log", 45 * 60)
        out.append({"name": "install", "ok": rc == 0, "say": f"exit {rc}", "log": f"{RUN}/logs/install.log"})
        if rc:
            return {"steps": out}
    for s in cfg["gate"]:
        t = time.time()
        rc = shell(s["run"], f"{RUN}/logs/{s['name']}.log", cfg["gateTimeoutMinutes"] * 60)
        out.append({"name": s["name"], "ok": rc == 0, "say": f"exit {rc}, {round(time.time() - t)} s", "log": f"{RUN}/logs/{s['name']}.log"})
    app = start_app(cfg)
    out.append({"name": "app", "ok": app["ok"], "say": app.get("why", "it answers" if cfg["app"]["kind"] == "web" else "prepared"), "log": app.get("log")})
    if app["ok"] and cfg["app"]["kind"] == "web":
        try:
            title = screenshot(cfg["app"]["url"], f"{RUN}/qa/first-look.png")
            out.append({"name": "browser", "ok": True, "say": f'opened a page titled "{title}", screenshot in {RUN}/qa/first-look.png', "log": None})
        except Stop as e:
            out.append({"name": "browser", "ok": False, "say": str(e), "log": None})
    stop_app(cfg)
    return {"steps": out}


def cmd_check(a):
    cfg = load_config()
    print(f"ok   {CONFIG} is valid")
    here = os.path.realpath(HERE).startswith(os.path.realpath(os.getcwd()) + os.sep)
    print(f"{'ok  ' if here else 'NOTE'} Prgo is {'in this repository, so cloud sessions will have it' if here else 'not in this repository: cloud sessions will not have it'}")
    for p in cfg["standards"] + cfg["background"]:
        if not os.path.exists(p):
            print(f"NOTE {p} does not exist")
    if not a.try_it:
        return print("PRGO-CHECK ok")
    if (read_json(f"{RUN}/run.json") or {}).get("state") == "running":
        raise Stop("a run is in this checkout: try the settings when it is over")
    res = job("try", a.wait)
    if res is None:
        return running("check")
    if res.get("error"):
        raise Stop(res["error"])
    for s in res["steps"]:
        print(f"{'ok  ' if s['ok'] else 'FAIL'} {s['name']}: {s['say']}")
        if not s["ok"] and s["log"]:
            print(tail(s["log"], 1200))
    left = git("status", "--porcelain")
    if left:
        print("NOTE git status is not empty now. Anything the checks leave behind must be ignored by git, or no run can start:\n" + left[:600])
    print("PRGO-CHECK " + ("ok" if all(s["ok"] for s in res["steps"]) else "failed"))


# --------------------------------------------------------------------------- verify, ship

def cmd_verify(a):
    r = load_run()
    problems = []
    if git("branch", "--show-current") != r["branch"]:
        raise Stop(f"the checkout is on {git('branch', '--show-current') or 'no branch'}, not on {r['branch']}")
    if not git_ok("merge-base", "--is-ancestor", r["base"], "HEAD"):
        raise Stop("the run's starting commit is no longer in the branch: its history was rewritten")
    commits = git("log", "--oneline", f"{r['base']}..HEAD").splitlines()
    if not commits:
        raise Stop("the run made no commit: there is nothing to push")
    if hashlib.sha256(open(f"{RUN}/spec.md", encoding="utf-8").read().encode()).hexdigest() != r["spec_sha"]:
        problems.append("the saved spec was changed during the run")
    stop_app(r["config"])
    res = job("gate", a.wait)
    if res is None:
        return running("verify")
    if res.get("error"):
        raise Stop(res["error"])
    # A gate that an agent left unread may describe an older commit.
    if res["head"] != head():
        res = job("gate", a.wait)
        if res is None:
            return running("verify")
    problems += [f"{s['name']} fails (exit {s['exit']})" for s in res["steps"] if s["exit"]]
    write_json(f"{RUN}/verify.json", {"head": res["head"], "problems": problems, "gate": res})
    print(f"{len(commits)} commit(s) on {r['branch']}")
    for s in res["steps"]:
        print(f"{'ok  ' if s['exit'] == 0 else 'FAIL'} {s['name']}")
    for kind in ("stops", "asks", "notes"):
        for x in res["guard"][kind]:
            print(f"{kind[:-1].upper()} {x}")
    print(f"PRGO-VERIFIED {'ok' if not problems else 'with problems: ' + '; '.join(problems)}")


def tame(text):
    """Agent-written text in a pull request pings nobody and closes no other issue."""
    out, fence = [], False
    for line in str(text or "").split("\n"):
        if line.strip().startswith("```"):
            fence = not fence
        if not fence:
            line = re.sub(r"(?i)\b(close[sd]?|fix(?:e[sd])?|resolve[sd]?)(:?\s+)(?=[\w./-]*#\d|https?://github)", r"\1\2issue ", line)
            line = "".join(p if p.startswith("`") else re.sub(r"(?<![\w/.])@(?=[A-Za-z0-9])", "@\u2060", p) for p in re.split(r"(`[^`]*`)", line))
        out.append(line)
    return "\n".join(out)


def load_result(path):
    data = read_json(path)
    for _ in range(3):
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except ValueError:
                break
        elif isinstance(data, dict) and "prBody" not in data and "result" in data:
            data = data["result"]
    if not isinstance(data, dict) or "prBody" not in data or data.get("status") not in ("clean", "questions", "needs-work"):
        raise Stop(f"{path} does not hold the workflow's result")
    return data


def pull_request(r, v, res):
    g = v["gate"]["guard"]
    if res.get("qaHead") and not head().startswith(res["qaHead"]):
        v["problems"].append(f"the app was last tried on {res['qaHead']}, not on the final commit")
    broken = res["status"] == "needs-work" or bool(v["problems"])
    asks = res["status"] == "questions" or bool(g["asks"])
    status = "needs work" if broken else "questions" if asks else "clean"
    title = f"{'' if status == 'clean' else f'[{status}] '}{r['title']}{f' (#' + str(r['issue']) + ')' if r['issue'] else ''}"
    b = []
    if r["issue"]:
        b += [f"{'Refs' if broken else 'Closes'} #{r['issue']}", ""]
    if v["problems"]:
        b += ["> [!WARNING]", "> The branch did not pass the last check before the push: " + "; ".join(v["problems"]) + ".", ""]
    if g["asks"]:
        b += ["## Confirm these changes to the tests", "Right only if the spec asks for them.", "", *[f"- {x}" for x in g["asks"]], ""]
    b += [tame(res["prBody"]).strip(), ""]
    if g["notes"]:
        b += ["## Worth a look", *[f"- {x}" for x in g["notes"]], ""]
    if res.get("checklist"):
        b += ["## Try it yourself", *[f"- [ ] {tame(c['where'])}{' as ' + tame(c['role']) if c.get('role') else ''}: {tame(c['do'])} **Expect:** {tame(c['pass'])}" for c in res["checklist"]], ""]
    b += ["## Checks before the push", "Run again by a script, after every agent had finished.", "", "| Check | Result | Seconds |", "|---|---|---|",
          *[f"| {s['name']} | {'pass' if s['exit'] == 0 else 'out of time' if s['exit'] == 124 else 'fail (exit ' + str(s['exit']) + ')'} | {s['seconds']} |" for s in v["gate"]["steps"]], ""]
    if r["notes"]:
        b += ["## About the spec", *[f"- {tame(n)}" for n in r["notes"]], ""]
    foot = "\n---\nBuilt by [Prgo](https://github.com/mrazzini/prgo). Nobody has read this code yet: the review and the merge are yours.\n"
    body = "\n".join(b)
    if len(body) > BODY_LIMIT:
        body = body[:BODY_LIMIT] + "\n\n_Cut here: GitHub limits the length of a description._\n"
    return status, title[:250], body + foot


def cmd_ship(a):
    r = load_run()
    if r.get("pushed"):
        raise Stop(f"this run has already pushed {r['branch']}: a run pushes once" + (f". Pull request: {r['pr']}" if r.get("pr") else ""))
    if r["state"] != "running":
        raise Stop("this run is over")
    res = load_result(a.result)
    v = read_json(f"{RUN}/verify.json")
    if not v or v["head"] != head() or git("branch", "--show-current") != r["branch"]:
        raise Stop(f"the branch is not the one that was verified: run `{CLI} verify` first")
    if git("status", "--porcelain"):
        raise Stop("there are uncommitted files: they would not be in the push")
    # Looked at again here, so that no file an agent could have written decides what is pushed.
    g = guard(r["config"], r["base"])
    if g["noPush"]:
        raise Stop("nothing was pushed: " + "; ".join(g["noPush"]) + f". The branch {r['branch']} stays in this checkout for you to look at")
    v["gate"]["guard"] = g
    if r["branch"] in r["config"]["protectedBranches"] or not r["branch"].startswith(r["config"]["branchPrefix"]):
        raise Stop(f"{r['branch']} is not a branch this run may push")
    if git_ok("ls-remote", "--exit-code", "--heads", "origin", f"refs/heads/{r['branch']}"):
        raise Stop(f"{r['branch']} already exists on origin: this run did not put it there")
    status, title, body = pull_request(r, v, res)
    write(f"{RUN}/pull-request.md", f"{title}\n\n{body}")
    write(f"{RUN}/report.md", str(res.get("diagnostics", "")) + "\n")
    draft = r["config"]["pullRequest"] == "draft" or status != "clean"
    unblock()
    p = subprocess.run(["git", "push", "origin", f"refs/heads/{r['branch']}:refs/heads/{r['branch']}"], capture_output=True, text=True)
    if p.returncode:
        if CLOUD:
            git("config", "remote.origin.pushurl", BLOCKED_PUSH)
        raise Stop(f"the push was refused: {p.stderr.strip()[-400:]}. Nothing else was tried")
    r.update(pushed=True, state="shipped")
    write_json(f"{RUN}/run.json", r)
    print(f"PUSHED {r['branch']} at {head()[:7]}")
    payload = {"title": title, "body": body, "head": r["branch"], "base": r["baseBranch"], "draft": draft}
    try:
        slug = repo_slug()
        try:
            pr = gh(f"repos/{slug}/pulls", "POST", payload)
        except Stop as e:
            if not draft or "draft" not in str(e).lower():
                raise
            print("NOTE this repository does not support draft pull requests: it is opened as a normal one")
            pr = gh(f"repos/{slug}/pulls", "POST", {**payload, "draft": False})
            draft = False
        r["pr"] = pr["html_url"]
        write_json(f"{RUN}/run.json", r)
        print(f"PRGO-SHIPPED {status}, {'draft' if draft else 'ready for review'}: {pr['html_url']}")
    except Stop as e:
        raise Stop(f"the branch is pushed but the pull request could not be opened: {e}. Its title and text are in {RUN}/pull-request.md")


def unblock():
    if git("config", "--get", "remote.origin.pushurl", check=False) == BLOCKED_PUSH:
        git("config", "--unset", "remote.origin.pushurl")


def cmd_status(a):
    r = load_run()
    print(f"{r['state'].upper()} {r['ref']}: {r['title']}\nbranch {r['branch']} from {r['baseBranch']} at {r['base'][:7]}, {len(git('log', '--oneline', r['base'] + '..HEAD').splitlines())} commit(s)")
    if r.get("pr"):
        print(r["pr"])


def cmd_abort(a):
    r = load_run()
    stop_app(r["config"])
    for n in ("ready", "gate", "app"):
        st = {**(read_json(f"{RUN}/jobs/{n}.json.pid") or {}), **(read_json(f"{RUN}/jobs/{n}.json") or {})}
        if st.get("result") is None and alive(st.get("pid")):
            kill_group(st["pid"])
    unblock()
    r["state"] = "aborted" if r["state"] == "running" else r["state"]
    write_json(f"{RUN}/run.json", r)
    print(f"The run is over. Nothing was deleted: its commits are on {r['branch']}, here only unless they were pushed.")


def main():
    p = argparse.ArgumentParser(prog="prgo.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True, metavar="command")

    def add(name, fn, wait=False):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        if wait:
            s.add_argument("--wait", type=int, default=100, help="seconds to wait before saying PRGO-RUNNING")
        return s
    add("check", cmd_check, True).add_argument("--try", dest="try_it", action="store_true")
    s = add("start", cmd_start)
    s.add_argument("what", nargs="*")
    s.add_argument("--base")
    s.add_argument("--profile", choices=["full", "lite"])
    s.add_argument("--lite", dest="profile", action="store_const", const="lite")
    s.add_argument("--trust-issue", action="store_true")
    s.add_argument("--again", action="store_true")
    add("ready", cmd_ready, True)
    add("gate", cmd_gate, True)
    add("guard", cmd_guard)
    add("app", cmd_app, True).add_argument("action", choices=["start", "stop"])
    add("browser", cmd_browser)
    add("verify", cmd_verify, True)
    add("ship", cmd_ship).add_argument("result")
    add("status", cmd_status)
    add("abort", cmd_abort)
    s = sub.add_parser("_work")
    s.add_argument("name")
    s.set_defaults(fn=lambda a: work(a.name))
    a = p.parse_args()
    try:
        at_root()
        a.fn(a)
    except Stop as e:
        print(f"STOP {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""chiprsi.py -- remote client for chiprsi_api: prompt the agent in exp-data-sft as if you were at its terminal.

Standard library only; copy this one file to the remote machine.
    export CHIPRSI_URL=http://127.0.0.1:8780      # e.g. through  ssh -L 8780:127.0.0.1:8780 host
    export CHIPRSI_TOKEN=crsi_...                  # or put it in ~/.config/chiprsi/token

    chiprsi.py chat                     interactive; keeps one session; Ctrl-C stops the running turn
    chiprsi.py chat --session SID       continue a session (--continue: the last one used)
    chiprsi.py ask "prompt"             one turn in a new session (--continue: the last one used; -: read stdin)
    chiprsi.py sessions                 list sessions
    chiprsi.py show SID                 a session's turns
    chiprsi.py replay SID N [--raw]     print (or follow) turn N's events
    chiprsi.py interrupt SID            stop the running turn

Project commands (run them in your RTL project; the grading and the agents run on the server):
    chiprsi init                 scaffold task.yaml from the existing RTL + testbench
    chiprsi check                validate the harness: deterministic grading, baseline passes
    chiprsi run -b 50m -n 4      start an optimization run (Opus 5.5 + exp-skill agents, sandboxed)
    chiprsi status / logs -f     follow progress (default: the last job started here; status --all lists jobs)
    chiprsi apply [JOB]          put the best design on a git branch with the PPA report
    chiprsi improve              propose a better skill from past runs (--show JOB prints a proposal)
    chiprsi cancel [JOB]         stop a job
"""
import argparse, base64, io, json, os, re, subprocess, sys, tarfile, time, urllib.error, urllib.request

CFG = os.path.expanduser("~/.config/chiprsi/last_session")
TOKEN_FILE = os.path.expanduser("~/.config/chiprsi/token")


def base():
    return os.environ.get("CHIPRSI_URL", "http://127.0.0.1:8780").rstrip("/")


def req(method, path, body=None, stream=False, timeout=60):
    tok = os.environ.get("CHIPRSI_TOKEN")
    if not tok and os.path.exists(TOKEN_FILE):
        tok = open(TOKEN_FILE).read().strip()
    if not tok:
        sys.exit("set CHIPRSI_TOKEN or put the token in " + TOKEN_FILE)
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(base() + path, data=data, method=method,
                               headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json",
                                        "Accept": "text/event-stream" if stream else "application/json"})
    try:
        resp = urllib.request.urlopen(r, timeout=None if stream else timeout)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error")
        except Exception:
            msg = e.reason
        sys.exit("error %d: %s" % (e.code, msg))
    except urllib.error.URLError as e:
        sys.exit("cannot reach %s: %s" % (base(), e.reason))
    if stream:
        return resp
    return json.loads(resp.read() or b"{}")


def sse(resp):
    """Yield (id, event dict) from a text/event-stream response."""
    eid, data = None, []
    for raw in resp:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data:
                yield eid, json.loads("\n".join(data))
            eid, data = None, []
        elif line.startswith("id:"):
            eid = int(line[3:].strip())
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())


# ---------------------------------------------------------------- rendering

DIM, BOLD, RED, RST = ("\033[2m", "\033[1m", "\033[31m", "\033[0m") if sys.stdout.isatty() else ("",) * 4


def short(x, n=160):
    s = x if isinstance(x, str) else json.dumps(x)
    s = s.replace("\n", " ⏎ ")
    return s if len(s) <= n else s[:n] + "…"


def tool_label(b):
    inp = b.get("input") or {}
    key = next((k for k in ("command", "file_path", "pattern", "path", "url", "query", "description", "prompt")
                if k in inp), None)
    return "%s(%s)" % (b.get("name"), short(inp[key], 120) if key else short(inp, 120))


class Printer:
    def __init__(self, raw=False):
        self.raw, self.partial, self.midline, self.last = raw, False, False, -1

    def out(self, s):
        sys.stdout.write(s)
        sys.stdout.flush()

    def nl(self):
        if self.midline:
            self.out("\n")
            self.midline = False

    def __call__(self, eid, ev):
        self.last = eid if eid is not None else self.last
        if self.raw:
            return self.out(json.dumps(ev) + "\n")
        t = ev.get("type")
        if t == "turn_start":
            self.out("%s[turn %s · %s · %s]%s\n" % (DIM, ev.get("turn"), ev.get("model") or "default model",
                                                   ev.get("permission_mode"), RST))
        elif t == "stream_event":
            self.partial = True
            e = ev.get("event", {})
            d = e.get("delta") or {}
            if e.get("type") == "content_block_delta" and d.get("type") == "text_delta" and not ev.get("parent_tool_use_id"):
                self.out(d.get("text", ""))
                self.midline = not d.get("text", "").endswith("\n")
        elif t == "assistant":
            sub = ev.get("parent_tool_use_id")
            for b in ev.get("message", {}).get("content", []):
                if b.get("type") == "text" and not self.partial and not sub:
                    self.out(b["text"] + "\n")
                elif b.get("type") == "tool_use":
                    self.nl()
                    self.out("%s%s⏺ %s%s\n" % ("  " if sub else "", BOLD, tool_label(b), RST))
        elif t == "user":
            c = ev.get("message", {}).get("content")
            for b in c if isinstance(c, list) else []:
                if b.get("type") == "tool_result":
                    body = b.get("content")
                    if isinstance(body, list):
                        body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                    body = str(body or "")
                    lines = body.count("\n") + 1 if body else 0
                    col = RED if b.get("is_error") else DIM
                    self.out("%s  ⎿ %s%s%s\n" % (col, short(body, 140), " (%d lines)" % lines if lines > 1 else "", RST))
        elif t == "result":
            self.nl()
            cost = ev.get("total_cost_usd")
            self.out("%s[%s · %s turns · %.0f s%s]%s\n" % (
                DIM, ev.get("subtype"), ev.get("num_turns"), (ev.get("duration_ms") or 0) / 1000,
                " · $%.2f" % cost if cost is not None else "", RST))
            if ev.get("is_error") and ev.get("result"):
                self.out(RED + str(ev["result"]) + RST + "\n")
        elif t in ("server_note", "server_error"):
            self.nl()
            self.out("%s[%s]%s\n" % (RED, ev.get("text") or ev.get("error"), RST))
        elif t == "turn_end":
            self.nl()
            if ev.get("status") != "done":
                self.out("%s[turn %s]%s\n" % (RED, ev.get("status"), RST))
                if ev.get("stderr_tail"):
                    self.out(DIM + ev["stderr_tail"] + RST + "\n")
            return "end"


def run_turn(sid, prompt, raw=False):
    p = Printer(raw)
    resp = req("POST", "/v1/sessions/%s/turns" % sid, {"prompt": prompt, "partial": True, "stream": True}, stream=True)
    n = None
    try:
        for eid, ev in sse(resp):
            if ev.get("type") == "turn_start":
                n = ev.get("turn")
            if p(eid, ev) == "end":
                return
        # connection dropped before turn_end: reconnect and resume after the last event seen
        while n is not None:
            print("%s[reconnecting]%s" % (DIM, RST), file=sys.stderr)
            resp = req("GET", "/v1/sessions/%s/turns/%d/events?after=%d" % (sid, n, p.last), stream=True)
            for eid, ev in sse(resp):
                if p(eid, ev) == "end":
                    return
    except KeyboardInterrupt:
        p.nl()
        print("%s[interrupting…]%s" % (DIM, RST))
        req("POST", "/v1/sessions/%s/interrupt" % sid, {})


def remember(sid):
    os.makedirs(os.path.dirname(CFG), exist_ok=True)
    open(CFG, "w").write(sid)


def last():
    return open(CFG).read().strip() if os.path.exists(CFG) else None


def new_session(name, model):
    s = req("POST", "/v1/sessions", {"name": name, "model": model})
    remember(s["id"])
    print("%s[session %s]%s" % (DIM, s["id"], RST))
    return s["id"]


# ---------------------------------------------------------------- project commands: init check run status logs apply improve

LAST_JOB = os.path.expanduser("~/.config/chiprsi/last_job")
HDL = (".sv", ".v")
SKIP_DIRS = {".git", ".chiprsi_build", "obj_dir", "build", "node_modules", "__pycache__", "sim_build", ".venv"}


def remember_job(jid):
    os.makedirs(os.path.dirname(LAST_JOB), exist_ok=True)
    open(LAST_JOB, "w").write(jid)


def job_id(arg):
    jid = arg or (open(LAST_JOB).read().strip() if os.path.exists(LAST_JOB) else None)
    if not jid:
        sys.exit("no job given and no last job on this machine")
    return jid


def project_root(start="."):
    d = os.path.abspath(start)
    while True:
        if os.path.exists(os.path.join(d, "task.yaml")):
            return d
        if os.path.dirname(d) == d:
            sys.exit("no task.yaml here or above: run `chiprsi init` in the project")
        d = os.path.dirname(d)


def git(*args, cwd=".", input=None, env=None, check=True):
    r = subprocess.run(["git"] + list(args), cwd=cwd, input=input, capture_output=True, env=env)
    if check and r.returncode:
        sys.exit("git %s: %s" % (" ".join(args), r.stderr.decode().strip()))
    return r.stdout.decode().strip() if r.returncode == 0 else None


def git_info(root):
    if git("rev-parse", "--is-inside-work-tree", cwd=root, check=False) != "true":
        return {}
    return {"head": git("rev-parse", "HEAD", cwd=root, check=False), "branch": git("branch", "--show-current", cwd=root, check=False),
            "dirty": bool(git("status", "--porcelain", "--", ".", cwd=root, check=False)),
            "prefix": git("rev-parse", "--show-prefix", cwd=root, check=False) or ""}


def project_files(root):
    if git("rev-parse", "--is-inside-work-tree", cwd=root, check=False) == "true":
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z", "--", "."], cwd=root,
                             capture_output=True).stdout.decode().split("\0")
        files = [f for f in out if f and os.path.isfile(os.path.join(root, f))]
    else:
        files = []
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if x not in SKIP_DIRS and not x.startswith(".")]
            files += [os.path.relpath(os.path.join(d, f), root) for f in fs]
    keep = []
    for f in files:
        if any(part in SKIP_DIRS for part in f.split(os.sep)[:-1]):
            continue
        if os.path.getsize(os.path.join(root, f)) > 10 << 20:
            print("%sskipping %s (over 10 MiB)%s" % (DIM, f, RST))
            continue
        keep.append(f)
    return keep


def pack(root):
    buf = io.BytesIO()
    files = project_files(root)
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for f in files:
            tf.add(os.path.join(root, f), arcname=f, recursive=False)
    data = buf.getvalue()
    print("%supload: %d files, %.1f KiB from %s%s" % (DIM, len(files), len(data) / 1024, root, RST))
    return base64.b64encode(data).decode()


def submit(kind, root=None, **opts):
    body = {"kind": kind, **{k: v for k, v in opts.items() if v is not None}}
    if root:
        body["project_tar_gz_b64"] = pack(root)
        body["git"] = git_info(root)
        if body["git"].get("dirty"):
            print("%snote: uncommitted changes are uploaded too; `chiprsi apply` branches from HEAD%s" % (DIM, RST))
    j = req("POST", "/v1/jobs", body, timeout=600)
    remember_job(j["id"])
    print("%s%s job %s%s" % (BOLD, kind, j["id"], RST))
    return j["id"]


def fmt_ev(e, full=False):
    t = time.strftime("%H:%M:%S", time.localtime(e["t"]))
    k, text = e["kind"], e.get("text", "")
    if k == "text" and not full:
        text = short(text, 300)
    mark = {"tool": BOLD + "⏺ ", "grade": BOLD + "▣ ", "best": BOLD + "★ ", "error": RED, "result": "✓ "}.get(k, "")
    col = DIM if k in ("start", "end", "note") else ""
    return "%s%s %-7s%s %s%s%s%s" % (DIM, t, e["src"], RST, col, mark, text, RST)


def follow_logs(jid, src=None, full=False):
    q = "/v1/jobs/%s/logs?follow=1%s" % (jid, "&src=" + src if src else "")
    last = -1
    while True:
        try:
            for eid, e in sse(req("GET", q + "&after=%d" % last, stream=True)):
                last = eid
                print(fmt_ev(e, full))
            return
        except (ConnectionError, OSError):
            time.sleep(2)


def parse_budget(s):
    m = re.fullmatch(r"\s*(?:(\d+)h)?\s*(?:(\d+)m?)?\s*", s)
    if not m or not (m.group(1) or m.group(2)):
        sys.exit("budget like 50m, 1h or 1h30m")
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def cmd_init(o):
    root = os.path.abspath(o.dir)
    out = os.path.join(root, "task.yaml")
    if os.path.exists(out) and not o.force:
        sys.exit("task.yaml exists (use --force to overwrite)")
    files = []
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in SKIP_DIRS and not x.startswith(".")]
        files += [os.path.relpath(os.path.join(d, f), root) for f in fs if f.endswith(HDL)]
    if not files:
        sys.exit("no .sv or .v files under %s" % root)
    mods, insts, ports, src = {}, {}, {}, {}
    for f in sorted(files):
        text = re.sub(r"//[^\n]*|/\*.*?\*/", "", open(os.path.join(root, f), errors="replace").read(), flags=re.S)
        src[f] = text
        for m in re.finditer(r"\bmodule\s+(?:automatic\s+|static\s+)?(\w+)\s*(#\s*\(.*?\)\s*)?(\(.*?\))?\s*;", text, re.S):
            mods[m.group(1)] = f
            ports[m.group(1)] = re.findall(r"(\w+)\s*(?=,|\)$|\)\s*$)", (m.group(3) or "").strip())
    for f, text in src.items():
        for m in re.finditer(r"\b(\w+)\s+(?:#\s*\(.*?\)\s*)?\w+\s*\(", text, re.S):
            if m.group(1) in mods:
                insts.setdefault(f, set()).add(m.group(1))
    tb_words = re.compile(r"(^|[/_.])(tb|tests?|bench|testbench|sim|verif)([/_.]|$)", re.I)
    is_tb_file = lambda f: bool(tb_words.search(f))
    tb_mods = [m for m, f in mods.items() if is_tb_file(f) or re.match(r"(tb_|test_)|.*(_tb|_test)$", m) or not ports[m]]
    used = set().union(*insts.values()) if insts else set()
    tb_top = o.tb_top or next((m for m in tb_mods if m not in used), None)
    if o.top:
        top = o.top
    else:
        cands = [m for m in insts.get(mods.get(tb_top), set()) if m not in tb_mods] if tb_top else []
        roots = [m for m in mods if m not in tb_mods and m not in used]
        top = (cands or roots or [None])[0]
    if not top:
        sys.exit("could not tell the design top; pass --top")
    tb_files = sorted({f for f in files if is_tb_file(f) or any(mods.get(m) == f for m in tb_mods)})
    d_files = sorted(set(files) - set(tb_files))
    dirs = sorted({os.path.dirname(f) for f in d_files})
    exts = sorted({os.path.splitext(f)[1] for f in d_files})
    globs = ["%s/**/*%s" % (dirs[0], e) for e in exts] if len(dirs) == 1 and dirs[0] else d_files
    clk = next((p for p in ports.get(top, []) if re.fullmatch(r"(i_)?(clk|clock|aclk|sys_clk)(_i)?", p, re.I)),
               next((p for p in ports.get(top, []) if "clk" in p.lower()), None))
    pass_re = None
    for f in tb_files:
        m = re.search(r'\$display\s*\(\s*"([^"%\\]*\b(?:PASS|PASSED|passed)\b[^"%\\]*)', src.get(f, ""))
        if m:
            pass_re = re.sub(r"([.^$*+?{}\[\]\\|()])", r"\\\1", m.group(1).strip().rstrip(":(").strip())
            break
    inc = set()
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in SKIP_DIRS and not x.startswith(".")]
        if any(f.endswith((".svh", ".vh")) for f in fs):
            inc.add(os.path.relpath(d, root))
    inc = sorted(inc)
    y = ["# chipRSI task: what `chiprsi check` grades and `chiprsi run` optimizes. Written by `chiprsi init`;",
         "# check every line, then run `chiprsi check`.",
         "chiprsi: 1",
         "name: %s" % os.path.basename(root),
         "design:",
         "  top: %s" % top,
         "  files: [%s]          # the files an optimizer may change (and add to, matching these globs)" % ", ".join(globs)]
    if inc:
        y.append("  include_dirs: [%s]" % ", ".join(inc))
    y += ["testbench:"]
    if tb_top:
        y += ["  top: %s" % tb_top, "  files: [%s]" % ", ".join(tb_files)]
    else:
        y += ["  # no testbench module found: give top + files, or a command that exits 0 on a pass", "  command: make test"]
    y += ["  pass_regex: %s       # must appear in the output (optional)" % (json.dumps(pass_re) if pass_re else "null"),
          "  timeout_s: 600",
          "target:",
          "  flow: ecp5-oss                # yosys synth_ecp5 + nextpnr-ecp5 (Lattice ECP5)",
          "  device: 45k",
          "  package: CABGA381",
          "  speed: 6",
          "  clock_port: %s" % (clk or "null   # no clock port found: a combinational design"),
          "  freq_mhz: 100                 # nextpnr's target; fmax is measured either way",
          "objective: area                 # area | fmax | area_delay",
          "gates:                          # limits a design must meet (null = none); `chiprsi check` shows the baseline",
          "  fmax_mhz_min: null",
          "  lut4_eq_max: null",
          "  dsp_max: null",
          "  ebr_max: null",
          "weights: {ff: 1, dsp: 3000, ebr: 1152}   # area = LUT4-eq + weighted FF, DSP, EBR",
          "notes: |",
          "  Constraints the testbench does not check (interface, latency, ...), for the optimizing agents."]
    open(out, "w").write("\n".join(y) + "\n")
    print("wrote %s\n  design top %s (%d file%s), testbench %s, clock %s, pass_regex %s"
          % (out, top, len(d_files), "s" * (len(d_files) != 1), tb_top or "(none: set testbench.command)", clk, pass_re))
    print("Check it, then: chiprsi check")


def show_metrics(name, r):
    m = (r or {}).get("metrics") or {}
    state = "PASS" if r.get("pass") else "FAIL at %s" % r.get("stage_failed")
    print("  %-9s %s  area %s (LUT4-eq %s, FF %s, DSP %s, EBR %s)  fmax %s MHz%s" % (
        name, state, m.get("area"), m.get("lut4_eq"), m.get("ff"), m.get("dsp"), m.get("ebr"), m.get("fmax_mhz"),
        "  score %s" % r["score"] if r.get("score") is not None else ""))
    for v in r.get("violations") or []:
        print("            %s%s%s" % (RED, v, RST))


def cmd_check(o):
    jid = submit("check", project_root(o.dir), name=o.name)
    follow_logs(jid)
    j = req("GET", "/v1/jobs/" + jid)
    s = j.get("summary") or {}
    if j["status"] != "done":
        sys.exit("check %s: %s" % (j["status"], j.get("error", "")))
    print()
    show_metrics("baseline", s["baseline"])
    print("  deterministic: %s%s" % ("yes" if s["deterministic"] else "NO", "" if s["deterministic"] else
                                     " (differs in %s)" % ", ".join(s["differs_in"])))
    m = s["baseline"].get("metrics") or {}
    if s["ready"]:
        print("%sready: `chiprsi run`%s" % (BOLD, RST))
        if m.get("fmax_mhz") and s["baseline"].get("gates", {}).get("fmax_mhz_min") is None:
            print("  tip: to keep timing while optimizing area, set gates.fmax_mhz_min (baseline routes at %s MHz)"
                  % m["fmax_mhz"])
    else:
        sys.exit("not ready: fix the testbench, synthesis or determinism problem above")


def cmd_run(o):
    jid = submit("run", project_root(o.dir), budget_min=parse_budget(o.budget), n=o.n, model=o.model,
                 effort=o.effort, name=o.name)
    if o.detach:
        print("follow it: chiprsi logs -f   |   chiprsi status")
        return
    print("%sfollowing the log; Ctrl-C detaches (the run continues)%s" % (DIM, RST))
    try:
        follow_logs(jid)
    except KeyboardInterrupt:
        print("\ndetached. chiprsi status | chiprsi logs -f | chiprsi cancel")
        return
    cmd_status(argparse.Namespace(job=jid, all=False))


def cmd_status(o):
    if o.all:
        for j in req("GET", "/v1/jobs")["jobs"]:
            s = j.get("summary") or {}
            best = (s.get("best") or {}).get("score")
            el = (j.get("ended") or time.time()) - (j.get("started") or j["created"])
            print("%-24s %-7s %-9s %-10s %5.0f min  %s%s" % (j["id"], j["kind"], j["status"], j["by"], el / 60,
                                                          "best %s " % best if best else "", j.get("name") or ""))
        return
    j = req("GET", "/v1/jobs/" + job_id(o.job))
    o_ = j.get("options") or {}
    el = (j.get("ended") or time.time()) - (j.get("started") or j["created"])
    print("%s%s job %s%s  %s  by %s  %.1f min%s" % (BOLD, j["kind"], j["id"], RST, j["status"], j["by"], el / 60,
          "  (budget %s min, %s agents, %s)" % (o_.get("budget_min"), o_.get("n"), o_.get("model")) if o_ else ""))
    if j.get("error"):
        print("  %s%s%s" % (RED, j["error"], RST))
    s = j.get("summary") or {}
    if s.get("baseline"):
        show_metrics("baseline", s["baseline"])
    for k, a in sorted((s.get("agents") or {}).items(), key=lambda x: int(x[0])):
        f = a.get("final")
        print("  agent %-3s %3d gradings, best seen %s%s%s" % (
            k, a.get("grades", 0), a.get("best_score"), "  $%.2f" % a["cost_usd"] if a.get("cost_usd") else "",
            "" if not f else "  | final: %s" % ("PASS score %s" % f["score"] if f["pass"] else "FAIL at %s" % f["stage_failed"])))
    if s.get("best"):
        show_metrics("best", s["best"])
        print("%sapply it: chiprsi apply %s%s" % (BOLD, j["id"], RST))
    if j["kind"] == "check" and "deterministic" in s:
        print("  deterministic: %s, ready: %s" % (s["deterministic"], s["ready"]))
    if j["kind"] == "improve" and j["status"] == "done":
        print("  proposal: %s diff lines; show it: chiprsi improve --show %s" % (s.get("diff_lines"), j["id"]))


def cmd_logs(o):
    jid = job_id(o.job)
    src = "agent%d" % o.agent if o.agent else None
    if o.follow:
        try:
            follow_logs(jid, src, o.full)
        except KeyboardInterrupt:
            print()
        return
    r = req("GET", "/v1/jobs/%s/logs%s" % (jid, "?src=" + src if src else ""))
    for e in r["events"][-o.lines:] if o.lines else r["events"]:
        print(fmt_ev(e, o.full))


def cmd_apply(o):
    r = req("GET", "/v1/jobs/%s/result" % job_id(o.job))
    root = project_root(o.dir)
    if git("rev-parse", "--is-inside-work-tree", cwd=root, check=False) != "true":
        sys.exit("%s is not in a git repository" % root)
    top = git("rev-parse", "--show-toplevel", cwd=root)
    prefix = git("rev-parse", "--show-prefix", cwd=root)
    base = (r.get("git") or {}).get("head")
    if not base or git("cat-file", "-e", base + "^{commit}", cwd=top, check=False) is None:
        base = git("rev-parse", "HEAD", cwd=top)
        print("%sthe run's base commit is not here; branching from HEAD %s%s" % (DIM, base[:10], RST))
    branch = o.branch or "chiprsi/" + r["id"]
    if git("rev-parse", "--verify", "--quiet", "refs/heads/" + branch, cwd=top, check=False) and not o.force:
        sys.exit("branch %s exists (use --force or --branch)" % branch)
    idx = os.path.join(git("rev-parse", "--git-dir", cwd=top) if os.path.isabs(git("rev-parse", "--git-dir", cwd=top))
                       else os.path.join(top, git("rev-parse", "--git-dir", cwd=top)), "chiprsi-index")
    env = dict(os.environ, GIT_INDEX_FILE=idx)
    try:
        git("read-tree", base, cwd=top, env=env)
        for path, b64 in sorted(r["files"].items()):
            blob = git("hash-object", "-w", "--stdin", cwd=top, input=base64.b64decode(b64))
            git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, prefix + path), cwd=top, env=env)
        for path in r.get("deleted") or []:
            git("update-index", "--force-remove", prefix + path, cwd=top, env=env)
        rep = git("hash-object", "-w", "--stdin", cwd=top, input=r["report_md"].encode())
        rpath = "%s.chiprsi/reports/%s.md" % (prefix, r["id"])
        git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (rep, rpath), cwd=top, env=env)
        tree = git("write-tree", cwd=top, env=env)
        b, m = (r.get("baseline") or {}).get("metrics") or {}, r["result"]["metrics"]
        msg = ("chipRSI run %s: score %s (%s)\n\narea %s -> %s, LUT4-eq %s -> %s, FF %s -> %s, fmax %s -> %s MHz.\n"
               "Graded by the chipRSI server on a clean copy of the project; full report in %s.\n"
               % (r["id"], r["result"]["score"], r["result"]["objective"], b.get("area"), m.get("area"),
                  b.get("lut4_eq"), m.get("lut4_eq"), b.get("ff"), m.get("ff"), b.get("fmax_mhz"), m.get("fmax_mhz"), rpath))
        commit = git("commit-tree", tree, "-p", base, "-m", msg, cwd=top)
        git("update-ref", "refs/heads/" + branch, commit, cwd=top)
    finally:
        if os.path.exists(idx):
            os.remove(idx)
    changed = git("diff", "--stat", base, commit, cwd=top)
    print("%sbranch %s%s at %s (your working tree is unchanged)\n%s\n\n%s" % (BOLD, branch, RST, commit[:10], changed,
                                                                         msg.split("\n")[2]))
    print("look: git diff %s %s   |   use: git switch %s" % (base[:10], branch, branch))


def cmd_improve(o):
    if o.show:
        p = req("GET", "/v1/jobs/%s/proposal" % job_id(o.show))
        print(p["proposal_md"] or "(no PROPOSAL.md)")
        print("\n" + (p["diff"] or "(the skill is unchanged)"))
        return
    jid = submit("improve", None, budget_min=parse_budget(o.budget), model=o.model, effort=o.effort,
                 runs=[x for x in (o.runs or "").split(",") if x] or None)
    try:
        follow_logs(jid)
    except KeyboardInterrupt:
        print("\ndetached. chiprsi status | chiprsi improve --show %s" % jid)
        return
    j = req("GET", "/v1/jobs/" + jid)
    if j["status"] == "done":
        cmd_improve(argparse.Namespace(show=jid))
        print("\n%sThe skill on the server is unchanged; this is a proposal for its owner to review.%s" % (DIM, RST))
    else:
        sys.exit("improve %s: %s" % (j["status"], j.get("error", "")))


def cmd_cancel(o):
    print(req("POST", "/v1/jobs/%s/cancel" % job_id(o.job), {}))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("chat")
    c.add_argument("--session")
    c.add_argument("--continue", dest="cont", action="store_true", help="continue the last session")
    c.add_argument("--name", default="")
    c.add_argument("--model")
    a = sub.add_parser("ask")
    a.add_argument("prompt", help="the prompt, or - to read it from stdin")
    a.add_argument("--session")
    a.add_argument("--continue", dest="cont", action="store_true", help="use the last session")
    a.add_argument("--name", default="")
    a.add_argument("--model")
    a.add_argument("--raw", action="store_true", help="print raw JSON events")
    sub.add_parser("sessions")
    s = sub.add_parser("show")
    s.add_argument("sid")
    r = sub.add_parser("replay")
    r.add_argument("sid")
    r.add_argument("n", type=int)
    r.add_argument("--raw", action="store_true")
    i = sub.add_parser("interrupt")
    i.add_argument("sid")
    x = sub.add_parser("init", help="scaffold task.yaml from the existing RTL + testbench")
    x.add_argument("--dir", default=".")
    x.add_argument("--top", help="design top module (default: guessed)")
    x.add_argument("--tb-top", help="testbench top module (default: guessed)")
    x.add_argument("--force", action="store_true")
    x = sub.add_parser("check", help="validate the harness on the server")
    x.add_argument("--dir", default=".")
    x.add_argument("--name")
    x = sub.add_parser("run", help="start an optimization run")
    x.add_argument("-b", "--budget", default="50m", help="wall clock per agent, e.g. 50m, 1h30m (default 50m)")
    x.add_argument("-n", type=int, default=4, help="agents in parallel (default 4)")
    x.add_argument("--model")
    x.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    x.add_argument("--name")
    x.add_argument("--dir", default=".")
    x.add_argument("--detach", action="store_true", help="start it and return")
    x = sub.add_parser("status", help="a job's progress (default: the last one)")
    x.add_argument("job", nargs="?")
    x.add_argument("--all", action="store_true", help="list recent jobs")
    x = sub.add_parser("logs", help="a job's log")
    x.add_argument("job", nargs="?")
    x.add_argument("-f", "--follow", action="store_true")
    x.add_argument("--agent", type=int)
    x.add_argument("--full", action="store_true", help="do not shorten the agents' text")
    x.add_argument("-n", "--lines", type=int, default=0)
    x = sub.add_parser("apply", help="put a run's best design on a git branch")
    x.add_argument("job", nargs="?")
    x.add_argument("--branch")
    x.add_argument("--force", action="store_true")
    x.add_argument("--dir", default=".")
    x = sub.add_parser("improve", help="propose a better skill from past runs")
    x.add_argument("--runs", help="comma list of run ids (default: every finished run)")
    x.add_argument("-b", "--budget", default="20m")
    x.add_argument("--model")
    x.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"])
    x.add_argument("--show", metavar="JOB", help="print a finished proposal")
    x = sub.add_parser("cancel", help="stop a job")
    x.add_argument("job", nargs="?")
    o = ap.parse_args()
    cmds = {"init": cmd_init, "check": cmd_check, "run": cmd_run, "status": cmd_status, "logs": cmd_logs,
            "apply": cmd_apply, "improve": cmd_improve, "cancel": cmd_cancel}
    if o.cmd in cmds:
        return cmds[o.cmd](o)

    if o.cmd == "sessions":
        for x in req("GET", "/v1/sessions")["sessions"]:
            print("%s  %-4s %3d turns  %-12s %s" % (x["id"], "BUSY" if x["busy"] else "", x["n_turns"],
                                                   x["created_by"], x["name"]))
    elif o.cmd == "show":
        x = req("GET", "/v1/sessions/" + o.sid)
        print(json.dumps({k: v for k, v in x.items() if k != "turns"}, indent=1))
        for t in x["turns"]:
            print("#%d %-11s %-8s %-8s %s" % (t["n"], t["status"], t["by"], "$%.3f" % t["cost_usd"] if t.get("cost_usd") is not None else "-", short(t["prompt_preview"], 90)))
    elif o.cmd == "replay":
        p = Printer(o.raw)
        for eid, ev in sse(req("GET", "/v1/sessions/%s/turns/%d/events" % (o.sid, o.n), stream=True)):
            p(eid, ev)
    elif o.cmd == "interrupt":
        print(req("POST", "/v1/sessions/%s/interrupt" % o.sid, {}))
    elif o.cmd == "ask":
        prompt = sys.stdin.read() if o.prompt == "-" else o.prompt
        sid = o.session or (last() if o.cont else None) or new_session(o.name, o.model)
        remember(sid)
        run_turn(sid, prompt, o.raw)
    elif o.cmd == "chat":
        sid = o.session or (last() if o.cont else None)
        if sid:
            print("%s[session %s]%s" % (DIM, sid, RST))
        else:
            sid = new_session(o.name, o.model)
        remember(sid)
        print("%sprompting %s · empty line sends · /quit to leave · Ctrl-C stops a turn%s" % (DIM, base(), RST))
        while True:
            lines = []
            try:
                while True:
                    line = input("> " if not lines else "  ")
                    if not line and lines:
                        break
                    if line:
                        lines.append(line)
                    if line.strip() in ("/quit", "/exit"):
                        return
            except (EOFError, KeyboardInterrupt):
                print()
                return
            run_turn(sid, "\n".join(lines))


if __name__ == "__main__":
    main()

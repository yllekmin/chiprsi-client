# chiprsi-client: the chipRSI CLI and VS Code extension

Clients for a chipRSI server: prompt its agent as if you were at its terminal, and have sandboxed agents optimize
your own RTL for area or fmax. The server itself is not part of this repository; you need its URL and a bearer
token (`crsi_...`) from whoever runs it.

Python 3.8+ standard library only; no install.

| Path | What |
|---|---|
| `chiprsi.py` | the CLI: one file to copy anywhere |
| `vscode-extension/` | the VS Code extension, a launcher for the same CLI (see its [README](vscode-extension/README.md)) |
| `examples/popcount32/` | a small complete project to try the project commands on |

## Connect

If the server only listens on its own 127.0.0.1, tunnel over SSH:

```bash
ssh -N -L 8780:127.0.0.1:8780 you@chiprsi-server &
export CHIPRSI_URL=http://127.0.0.1:8780 CHIPRSI_TOKEN=crsi_...
```

The token can also live in `~/.config/chiprsi/token` (mode 600), which the VS Code extension's *Set Token…* writes.

## Talk to the agent

```bash
python3 chiprsi.py chat                         # interactive; empty line sends; Ctrl-C stops the running turn
python3 chiprsi.py ask "Summarize RESULTS.md"   # one turn, new session
python3 chiprsi.py ask --continue "and stage 3?"
python3 chiprsi.py ask - < long_prompt.md       # prompt from stdin
python3 chiprsi.py sessions | show SID | replay SID N [--raw] | interrupt SID
```

## Project commands: optimize your own RTL

Run these in your RTL project (a git repository). Only Python 3 and git are needed locally; grading and the
optimizing agents run on the server.

```bash
chiprsi init                 # scaffold task.yaml from the existing RTL + testbench (guesses top, clock, pass string)
chiprsi check                # upload, grade the baseline twice: the testbench passes, synthesis, routing, determinism
chiprsi run -b 50m -n 4      # n sandboxed agents optimize for task.yaml's objective
chiprsi status / logs -f     # progress: gradings, best score per agent; `status --all` lists jobs
chiprsi apply [JOB]          # branch chiprsi/<job> with the best design + .chiprsi/reports/<job>.md; working tree untouched
chiprsi improve              # an agent compares best and worst agents of past runs and proposes a skill diff
chiprsi cancel [JOB]
```

`task.yaml` says what the design is (`design.top`, `design.files`: the files an optimizer may change), how to test
it (`testbench.top/files` built with `verilator --binary`, or `testbench.command`; `pass_regex`), the target
(ECP5 device, package, speed, clock port), the `objective` (`area`, `fmax`, `area_delay`) and the `gates`
(`fmax_mhz_min`, `lut4_eq_max`, `ff_max`, `dsp_max`, `ebr_max`, `area_max`). `examples/popcount32/` is a complete
project.

Each run is graded on the server with yosys lint, your testbench, `synth_ecp5` (area = LUT4-equivalents + weighted
FF/DSP/EBR) and `nextpnr-ecp5` (routed fmax); the score is relative to the design you uploaded. Only the files in
`design.files` are taken from each agent, so changes to the testbench or `task.yaml` count for nothing.

Limits today: Lattice ECP5 and the open-source flow only; RTL simulation only (the netlist is not simulated);
designs with inout ports get no fmax; one testbench, so whatever it does not check, an agent may change (say it in
`notes`).

## VS Code extension

Build the package with `python3 vscode-extension/build_vsix.py` (it bundles `chiprsi.py`), then
`code --install-extension vscode-extension/chiprsi-0.2.0.vsix`. Setup and commands are in
[vscode-extension/README.md](vscode-extension/README.md).

# chipRSI for VS Code

Prompt the chipRSI agent (Claude Code working in `exp-data-sft` on the chipRSI server) from VS Code. Each command
opens an integrated terminal running the bundled `chiprsi` CLI, so you see the agent stream its work and its tool
calls. Ctrl-C in that terminal stops the running turn.

## Commands (Command Palette: "chipRSI")

| Command | Does |
|---|---|
| Start Chat (new session) | interactive chat in a terminal; also the status-bar item and Cmd/Ctrl+Alt+R |
| Continue Last Session | chat in the last session used |
| Ask… | one prompt, continuing the last session |
| Ask About Selection… | sends the selected code (with file and lines) plus your question; also in the editor's right-click menu |
| List Sessions | `chiprsi sessions` |
| Open CLI Terminal | a terminal where `chiprsi` is on PATH (`chiprsi ask`, `replay`, `interrupt`, ...) |
| Init Project / Check Project | `chiprsi init` / `chiprsi check` in the workspace folder |
| Run Optimization… | asks for the budget and the number of agents, then `chiprsi run -b … -n …` |
| Job Status / Follow Job Log | `chiprsi status` / `chiprsi logs -f` for the last job |
| Apply Best Design to a Git Branch | `chiprsi apply`: branch `chiprsi/<job>` with the design and the PPA report |
| Propose a Better Skill | `chiprsi improve` |
| Set Token… | saves your token to `~/.config/chiprsi/token` (mode 600), where the CLI reads it |
| Check Connection | checks the server, the token, and lists how many sessions exist |
| Open SSH Tunnel | `ssh -N -L 8780:127.0.0.1:8780 <chiprsi.sshHost>` in its own terminal |

`chiprsi` is also put on PATH in every integrated terminal (setting `chiprsi.addCliToPath`).

## Setup

1. Install: `code --install-extension chiprsi-0.2.0.vsix` (or Extensions view, "…" menu, Install from VSIX).
2. **On your laptop, not over Remote-SSH:** set `chiprsi.sshHost` to the server's `~/.ssh/config` alias, then run
   *chipRSI: Open SSH Tunnel*. **Over Remote-SSH to the server itself:** no tunnel is needed; the default
   `chiprsi.url` (`http://127.0.0.1:8780`) already points at the server.
3. *chipRSI: Set Token…* with the token from `python3 server.py add-token NAME` on the server.
4. *chipRSI: Check Connection*, then *chipRSI: Start Chat*.

Needs Python 3.8+ where the extension runs (`chiprsi.python`). The extension runs wherever the workspace is, so in a
Remote-SSH window it runs on the remote machine. Windows: the CLI and `chiprsi.cmd` are included, but untested.

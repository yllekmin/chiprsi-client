// chipRSI VS Code extension: thin launcher for the bundled chiprsi CLI (chiprsi.py).
// Every command opens an integrated terminal that runs the CLI, so what you see is exactly the CLI's output,
// and Ctrl-C there interrupts the running turn. No dependencies.
const vscode = require("vscode");
const fs = require("fs");
const os = require("os");
const path = require("path");
const http = require("http");
const https = require("https");

const TOKEN_FILE = path.join(os.homedir(), ".config", "chiprsi", "token");
let ctx;

function cfg() {
  return vscode.workspace.getConfiguration("chiprsi");
}

function cliPath() {
  return path.join(ctx.extensionPath, "chiprsi.py");
}

function binDir() {
  return path.join(ctx.extensionPath, "bin");
}

function quote(s) {
  if (process.platform === "win32") return '"' + s.replace(/"/g, '""') + '"';
  return "'" + s.replace(/'/g, "'\\''") + "'";
}

function cli(args) {
  return [cfg().get("python"), cliPath(), ...args].map((a, i) => (i === 0 && !/\s/.test(a) ? a : quote(a))).join(" ");
}

function hasToken() {
  return fs.existsSync(TOKEN_FILE) && fs.readFileSync(TOKEN_FILE, "utf8").trim().length > 0;
}

async function ensureToken() {
  if (hasToken()) return true;
  const pick = await vscode.window.showWarningMessage("chipRSI has no token yet.", "Set Token…");
  if (pick) await setToken();
  return hasToken();
}

function terminal(name, command, opts = {}) {
  const t = vscode.window.createTerminal({ name, env: { CHIPRSI_URL: cfg().get("url") }, ...opts });
  t.show();
  if (command) t.sendText(command, true);
  return t;
}

async function run(name, args, cwd) {
  if (!(await ensureToken())) return;
  terminal(name, cli(args), cwd ? { cwd } : {});
}

function projectDir() {
  const ed = vscode.window.activeTextEditor;
  const f = ed && vscode.workspace.getWorkspaceFolder(ed.document.uri);
  const w = f || (vscode.workspace.workspaceFolders || [])[0];
  if (!w) vscode.window.showWarningMessage("Open your RTL project folder first.");
  return w && w.uri.fsPath;
}

async function project(args) {
  const d = projectDir();
  if (d) await run("chipRSI", args, d);
}

async function runJob() {
  const b = await vscode.window.showInputBox({ prompt: "Time budget per agent", value: "50m", ignoreFocusOut: true });
  if (!b) return;
  const n = await vscode.window.showInputBox({ prompt: "Agents in parallel", value: "4", ignoreFocusOut: true,
    validateInput: (v) => (/^[1-9][0-9]*$/.test(v) ? null : "a positive number") });
  if (!n) return;
  await project(["run", "-b", b, "-n", n]);
}

function promptFile(text) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "chiprsi-"));
  const f = path.join(dir, "prompt.md");
  fs.writeFileSync(f, text, { mode: 0o600 });
  return f;
}

async function ask(prefix) {
  const q = await vscode.window.showInputBox({
    prompt: "Prompt for the chipRSI agent (continues the last session)",
    placeHolder: "e.g. Summarize the last run in rsi_runs/",
    ignoreFocusOut: true,
  });
  if (!q) return;
  if (!(await ensureToken())) return;
  const f = promptFile((prefix ? prefix + "\n\n" : "") + q);
  terminal("chipRSI", cli(["ask", "--continue", "-"]) + " < " + quote(f));
}

async function askSelection() {
  const ed = vscode.window.activeTextEditor;
  if (!ed || ed.selection.isEmpty) return vscode.window.showInformationMessage("Select some text first.");
  const sel = ed.document.getText(ed.selection);
  const rel = vscode.workspace.asRelativePath(ed.document.uri);
  const a = ed.selection.start.line + 1, b = ed.selection.end.line + 1;
  const lang = ed.document.languageId;
  return ask(`From my editor, ${rel} lines ${a}-${b} (this file is on my machine, not necessarily in your repo):\n\n\`\`\`${lang}\n${sel}\n\`\`\``);
}

async function setToken() {
  const tok = await vscode.window.showInputBox({
    prompt: "chipRSI bearer token (crsi_…), from `python3 server.py add-token NAME` on the server",
    password: true,
    ignoreFocusOut: true,
    validateInput: (v) => (v.trim().startsWith("crsi_") ? null : "a chipRSI token starts with crsi_"),
  });
  if (!tok) return;
  fs.mkdirSync(path.dirname(TOKEN_FILE), { recursive: true, mode: 0o700 });
  fs.writeFileSync(TOKEN_FILE, tok.trim() + "\n", { mode: 0o600 });
  try { fs.chmodSync(TOKEN_FILE, 0o600); } catch (e) { /* Windows */ }
  vscode.window.showInformationMessage("chipRSI token saved to " + TOKEN_FILE);
}

function get(url, token) {
  return new Promise((resolve, reject) => {
    const lib = url.startsWith("https:") ? https : http;
    const req = lib.get(url, { headers: token ? { Authorization: "Bearer " + token } : {}, timeout: 8000 }, (res) => {
      let body = "";
      res.on("data", (c) => (body += c));
      res.on("end", () => resolve({ code: res.statusCode, body }));
    });
    req.on("timeout", () => req.destroy(new Error("timed out")));
    req.on("error", reject);
  });
}

async function check() {
  const url = cfg().get("url").replace(/\/$/, "");
  try {
    const h = await get(url + "/v1/health");
    let health;
    try { health = JSON.parse(h.body); } catch (e) { health = null; }
    if (h.code !== 200 || !health || !health.version) {
      return vscode.window.showErrorMessage(`${url} answered, but it is not a chipRSI server (HTTP ${h.code}). Check chiprsi.url and the tunnel's port.`);
    }
    if (!hasToken()) return vscode.window.showWarningMessage(`Server OK (${health.workdir}), but no token is set.`, "Set Token…").then((p) => p && setToken());
    const s = await get(url + "/v1/sessions", fs.readFileSync(TOKEN_FILE, "utf8").trim());
    if (s.code === 401) return vscode.window.showErrorMessage("Server OK, but it rejected the token.", "Set Token…").then((p) => p && setToken());
    const n = JSON.parse(s.body).sessions.length;
    vscode.window.showInformationMessage(`chipRSI OK: ${url}, agent in ${health.workdir}, ${n} session(s).`);
  } catch (e) {
    const tip = cfg().get("sshHost") ? " Is the tunnel open? (chipRSI: Open SSH Tunnel)" : " Is the server running, or a tunnel needed?";
    vscode.window.showErrorMessage(`Cannot reach ${url}: ${e.message}.${tip}`);
  }
}

function openTunnel() {
  const host = cfg().get("sshHost");
  if (!host) {
    return vscode.window.showWarningMessage("Set chiprsi.sshHost (an ~/.ssh/config alias or user@host) first.", "Open Settings")
      .then((p) => p && vscode.commands.executeCommand("workbench.action.openSettings", "chiprsi"));
  }
  const local = new URL(cfg().get("url")).port || "8780";
  const remote = cfg().get("remotePort");
  terminal("chipRSI tunnel", `ssh -N -o ExitOnForwardFailure=yes -L ${local}:127.0.0.1:${remote} ${quote(host)}`);
  vscode.window.showInformationMessage("Tunnel terminal opened; keep it running. Then run chipRSI: Check Connection.");
}

function setupPath() {
  const env = ctx.environmentVariableCollection;
  env.clear();
  try { fs.chmodSync(path.join(binDir(), "chiprsi"), 0o755); } catch (e) { /* Windows or read-only */ }
  if (cfg().get("addCliToPath")) {
    env.prepend("PATH", binDir() + path.delimiter);
    env.replace("CHIPRSI_URL", cfg().get("url"));
    env.replace("CHIPRSI_PYTHON", cfg().get("python"));
  }
}

function activate(context) {
  ctx = context;
  setupPath();
  const reg = (id, fn) => context.subscriptions.push(vscode.commands.registerCommand(id, fn));
  reg("chiprsi.chat", () => run("chipRSI", ["chat"]));
  reg("chiprsi.continueChat", () => run("chipRSI", ["chat", "--continue"]));
  reg("chiprsi.ask", () => ask(""));
  reg("chiprsi.askSelection", askSelection);
  reg("chiprsi.sessions", () => run("chipRSI", ["sessions"]));
  reg("chiprsi.openTerminal", () => {
    const t = terminal("chipRSI CLI", null, { env: { CHIPRSI_URL: cfg().get("url"), PATH: binDir() + path.delimiter + process.env.PATH } });
    t.sendText("chiprsi --help", true);
  });
  reg("chiprsi.init", () => project(["init"]));
  reg("chiprsi.checkProject", () => project(["check"]));
  reg("chiprsi.run", runJob);
  reg("chiprsi.status", () => project(["status"]));
  reg("chiprsi.logs", () => project(["logs", "-f"]));
  reg("chiprsi.apply", () => project(["apply"]));
  reg("chiprsi.improve", () => run("chipRSI", ["improve"]));
  reg("chiprsi.setToken", setToken);
  reg("chiprsi.check", check);
  reg("chiprsi.openTunnel", openTunnel);
  context.subscriptions.push(vscode.workspace.onDidChangeConfiguration((e) => e.affectsConfiguration("chiprsi") && setupPath()));

  const item = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 50);
  item.text = "$(hubot) chipRSI";
  item.tooltip = "chipRSI: start a chat with the agent (Cmd/Ctrl+Alt+R)";
  item.command = "chiprsi.chat";
  item.show();
  context.subscriptions.push(item);
}

function deactivate() {}

module.exports = { activate, deactivate };

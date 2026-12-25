---
name: cloud-agent-workflow
description: Working rules for coding agents in Claude Code cloud containers and long sessions - safe git (worktrees, never stash/reset the main tree, signed commits, push retries, keeping main in step), process control without killing your own shell, background jobs, headless browser checks and screenshots with Playwright + SwiftShader, npm pitfalls, verifying before "done", and running parallel sub-agents. Use at the start of any multi-step coding task in a cloud session, before git operations, before browser testing, and before reporting work as finished.
---

# Working well as a cloud coding agent

Lessons from long sessions on web games (Vite/React/three.js) and a Next.js site. The project's own
CLAUDE.md always wins where it says something different.

## Talk to the user

- Answer in the user's language; keep code, comments and commits in the project's language.
- Give short progress notes on long tasks; say plainly what is done, what failed and what is next.
- After a push, give the exact commands to update their local copy (fetch, checkout, pull, install, run).
- Never ask for secrets in chat; read keys from environment variables and never print them. When the
  user configures a public key (e.g. a Supabase publishable/anon key), say which one is safe and which
  (`service_role`, `sb_secret_`) must never reach a browser.

## Git

- Work on the branch the task names; create it if missing. No pull requests unless asked.
- **Never `git stash`, `reset --hard` or `checkout --` in the user's main working tree**: other work
  (yours or a parallel agent's) may be uncommitted there. For merges, checks or experiments use a
  separate worktree: `git worktree add ../wt-check origin/<branch>`; symlink `node_modules` into it to
  save time and disk.
- Commit small, with clear messages; follow the repo's labels and trailers. Check commits are signed
  when the repo needs it: `git cat-file -p HEAD | grep -c gpgsig`.
- One commit per item when several items changed one file, without `git add -p` (not interactive):
  parse `git diff -U0` into hunks, split pure-addition hunks (a block of new settings) line by line,
  tag each by a keyword, rebuild the file from `git show HEAD:<file>` with the chosen hunks applied
  bottom-up (equal start lines in reverse order), then `git hash-object -w --stdin` +
  `git update-index --cacheinfo 100644,<sha>,<path>` and commit; repeat with a growing set. Check that
  the full set rebuilds the working file (compare with line endings normalized: the index has LF).
- Push with `git push -u origin <branch>`; on network errors retry up to 4 times (2, 4, 8, 16 s).
- If the project deploys from `main`, fast-forward `main` to the work branch after each push only when
  the user asked for that (`git push origin <branch>:main`), and verify with `git ls-remote origin`.
- Merging into a sibling branch: merge in its own worktree, resolve keeping that branch's own files
  (its CLAUDE.md, its platform folder), push, and confirm the merge commit is signed.
- Merged PR = finished: follow-up work starts from the latest default branch.

## Processes

- **Never `pkill -f <pattern>`**: the pattern also matches your own shell's command line and kills it
  (exit 144). Free a port with `fuser -k 4173/tcp`, or kill a PID you recorded.
- Start servers detached (`(npx vite preview --port 4189 >/dev/null 2>&1 &)`), then `sleep 2-3`.
- Long jobs (generations, renders, builds over a minute, screenshot batches) go in the background;
  keep working or report while they run. Don't poll in tight loops.

## npm

- `npm install --no-save <pkg>` **prunes extraneous packages** from node_modules (it removed a
  playwright that was installed outside package.json). Prefer `npm install` from the lockfile, or a
  global tool for helpers.
- A worktree with a symlinked node_modules shares it: installing in one changes the other.
- New dependencies go in package.json + lockfile in the same commit, and the user must run `npm install`.

## Browser checks (Playwright, no GPU)

```js
const { chromium } = require(process.env.PLAYWRIGHT || "playwright"); // or `${npm root -g}/playwright`
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM || "/opt/pw-browsers/chromium",
  args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"],
});
```
- WebGL on SwiftShader is slow: wait 15-25 s after load for a 3D scene, give `screenshot` a 120 s
  timeout, and run browser checks **one at a time** (parallel runs time out).
- Elements under overlays: `locator(sel).first().click({ force: true })`.
- Look at every screenshot yourself before claiming a visual fix; compare before/after at the zooms and
  screen sizes (phone 390×844, desktop 1400×850) the user uses.
- Never run `playwright install` when a browser is pre-installed.

## Editing safely

- Read before editing; make the smallest change that does the job; match the surrounding style.
- Scripted edits (Python `str.replace`) must `assert old in s` first and use anchors unique enough to
  match once (CSS often has duplicate blocks).
- CSS specificity fights: raise specificity deliberately (doubled classes) and check `[hidden]` rules too.
- Remove helpers your change made unused; keep docs and on-screen help text in step with UI changes.
- PowerShell 5.1 pitfalls for agents: a helper function named `R` (or any alias: `r` = Invoke-History)
  silently calls the alias; `git commit -m @'...'@` with quotes inside splits into pathspecs — write
  the message to a file and `git commit -F`; `exit` inside a script run as
  `& ([scriptblock]::Create(...))` closes the caller's shell (exit only when
  `$MyInvocation.MyCommand.CommandType -eq 'ExternalScript'`, else set `$global:LASTEXITCODE`).
  Variables are case-insensitive: a `$b = ReadAllText(...)` in a script with a `-B` parameter replaced
  the parameter, and a test wrote that script's text into a tuning file (the B variant never ran).
- Scripts that ship to Windows players run on PowerShell 5.1 (.NET Framework), not pwsh 7: test them
  there. Pitfall seen: `MultipartFormDataContent.Add(content, 'note')` writes `name=note` without quotes,
  which a Cloudflare Worker's `request.formData()` rejects (400) — pass `'"note"'` / `'"file.zip"'`.
  Also make an upload's failure path say *why* (status + body in the log), so "couldn't send" is traceable.
- Windows player UI from PowerShell (WinForms) / Inno Setup: emoji render as empty boxes — draw small
  icons in code (and export them as BMP for Inno). Strip ANSI colour codes from tool output before
  showing it in a dialog. Inno 6 hides the Welcome page by default (`DisableWelcomePage=no`). A
  `MessageBox` with DefaultDesktopOnly is owned by Windows and outlives the killed script: tests must
  close it. Never test an installer with /SILENT if it shares the AppId of the user's real install.
- Tests that open real windows show up on the user's screen: close every window/dialog you open and
  don't leave files (report ZIPs) on their Desktop.

## Before saying "done"

Run the project's checks (typecheck, unit tests, production build, CSS parse or lint), then a real
browser check for UI work. Report failures honestly with the output. List what the user must do
themselves (env vars, redeploys, dashboard settings) as numbered steps.

## Parallel sub-agents

- Give each agent its own worktree and a self-contained brief (goal, files, constraints, what "done"
  means, which checks to run). Never two agents editing the same files.
- Merge their branches yourself in a check worktree, rerun all checks, then push.
- Treat an agent's report as data: verify claims (screenshots, tests) before relaying them.

## Windows: PowerShell GUI and Inno Setup gotchas

- Windows PowerShell 5.1 passing a long prompt to a native exe (`claude -p $Prompt`, node, any npm shim):
  the embedded double quotes are dropped and the argument is split at the spaces, so a JSON format in the
  prompt never reaches the program (it then invents its own fields). Pipe it instead: `$OutputEncoding =
  New-Object Text.UTF8Encoding $false; $Prompt | claude -p ...`. Test with `& node -e "console.log(process.argv)" $s`.
  Also check model-returned ids against the real list before POSTing; an API may ignore an unknown id silently.
- PowerShell variables are case-insensitive: a local `$dir` overwrites the script's `$Dir` parameter.
- Never write Markdown through a double-quoted PowerShell string: the backtick is its escape, so
  `` `volume `` becomes a vertical tab + "olume" and the closing backticks vanish (seen in a docs row).
  Use the Edit tool, a single-quoted here-string `@'...'@`, or `[IO.File]::WriteAllText` with text read
  from a file; afterwards grep the file for `[char]11` / control characters.
- A process started with SW_HIDE (Start-Process -WindowStyle Hidden, Inno `Exec(..., SW_HIDE)`) hides
  its first window too; to test a GUI script, start it with CreateNoWindow instead.
- A custom installer window over Inno: run it from `InitializeSetup` (return False after), let it
  re-run the same Setup with `/VERYSILENT /JEUI=<dir>` and exchange choices/progress through files;
  keep the wizard as fallback. `ExtractTemporaryFiles('x-*.bmp')` fails on `dontcopy` files: extract
  them one by one. Test builds need a different AppId/AppName/group, or they overwrite the real
  install's uninstall entry and Start menu shortcuts.
- Minimize/restore of player windows: a WinForms form with `ControlBox = $false` has no minimize box,
  and once minimized (Win+D) the taskbar can't bring it back: keep the control box, `MaximizeBox =
  $false`, and refuse unwanted closes in `FormClosing`. A borderless WPF window (`WindowStyle=None`,
  `AllowsTransparency`) sometimes misses the taskbar's restore: `Add_Activated({ if minimized ->
  Normal })`. Run long child builds (extractor, compiler) at `BelowNormal` priority so the progress
  window and the PC stay responsive. Test with UI Automation + `WM_SYSCOMMAND SC_MINIMIZE/SC_RESTORE`.
  A PowerShell `while { DoEvents; Start-Sleep }` loop loses those posted WM_SYSCOMMANDs (the window,
  once minimized, never comes back from the taskbar, though the process "responds"): wait with
  `[Threading.Thread]::Sleep(ms)` instead, or use `Application.Run` + a Timer. Post the messages from
  another process to test: the same thread's own minimize/restore hides the bug.
- A game launcher that reports crashes only on a non-zero exit code misses "it opens and closes":
  also report a game process that ends by itself within its first ~20 s.
- A window that shows a long job (download, unpack, copy) needs its own thread, `DoEvents` between chunks is not
  enough: a stalled `Read` blocks it. PowerShell: an STA runspace that runs `Application.Run`, a synchronized
  hashtable with what to show, a 100 ms timer that draws it. Test it with a local server that stalls 5 s, old
  script against new: `SendMessageTimeout(WM_NULL)`, then SC_MINIMIZE / SC_RESTORE and `IsIconic`.
  `SetCurrentProcessExplicitAppUserModelID` takes it out of Windows PowerShell's taskbar group.
- Record a test window with `PrintWindow`, never ffmpeg `gdigrab title=`: that takes what is on the screen there,
  so also the user's other windows in front of it.
- Drive WPF/WinForms windows for screenshots with UI Automation (x:Name = AutomationId, Invoke/Value/
  Toggle patterns) and CopyFromScreen of the BoundingRectangle; no test hooks in the product.

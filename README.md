# LimitNap

**Pause a Codex task near its usage limit and resume in the same conversation after a reset.**

LimitNap is an open-source macOS menu bar app for long Codex tasks. Choose the chats to watch, set a pause threshold per account, and add optional instructions for the next turn. The menu shows pending resumes, estimated reset times and, optionally, Claude Code usage. Available in English and Japanese.

[Website](https://milkywebboy.milkywebboy.chatgpt.site/limitnap/?lang=en) · [日本語ガイド](docs/ja.md) · [Build from source](#build-on-your-mac) · [DMG and Homebrew](#dmg-and-homebrew) · [First run](#first-run) · [Recovery rules](#how-recovery-works) · [Report an issue](https://github.com/milkywebboy/LimitNap/issues)

For example, set a test session to pause at 95% usage. When a monitored window reaches that threshold, LimitNap requests an interruption. It checks that all affected limits have recovered and that the account, workspace and turn still match before sending a new prompt in the original chat. You can ask it to “Check the last test result before continuing.” The Mac must stay awake with LimitNap and the shared Codex window open.

<p align="center">
<img src="docs/menu.png" width="375" alt="The ALL tab with usage and watched sessions across accounts. Sample data.">
</p>

**Experimental v0.6.0 · MIT · Independent project.** Usage reporting can lag. LimitNap cannot guarantee zero credit spend. Start with an unimportant session. Automatic control is off until you choose to enable it.

## Build on your Mac

LimitNap targets macOS 13 or later. For Codex, we recommend a Mac with Apple silicon running macOS 14 or later. Install a compatible ChatGPT desktop app with Codex at `/Applications/ChatGPT.app`. All installation methods use `/usr/bin/python3` (3.9 or later) from Xcode Command Line Tools. Building from source also uses Git, Make and Swift. No pip or npm packages are needed.

Run these commands in Terminal to test and install the v0.6.0 source release.

```sh
git clone --branch v0.6.0 https://github.com/milkywebboy/LimitNap.git
cd LimitNap
make test
make install
```

`make install` builds and signs the app locally with an ad hoc signature, installs it at `~/Applications/LimitNap.app`, and opens the panel. If you want to preview the menu before installing, run these commands from the checkout **instead of** `make install`. The demo uses sample data and does not contact Codex.

```sh
make build
dist/LimitNap.app/Contents/MacOS/LimitNap --demo --show
```

## DMG and Homebrew

See the [v0.6.0 release notes](https://github.com/milkywebboy/LimitNap/releases/tag/v0.6.0). The universal binary is ad hoc signed, has no Developer ID signature, and has not been notarized by Apple. macOS may block it. If that happens, review the source and build locally.

**DMG.** Download [LimitNap-0.6.0.dmg](https://github.com/milkywebboy/LimitNap/releases/download/v0.6.0/LimitNap-0.6.0.dmg) and its [SHA-256 file](https://github.com/milkywebboy/LimitNap/releases/download/v0.6.0/LimitNap-0.6.0.dmg.sha256) to the same folder. Run the following in that folder and confirm that the result is `OK` before opening the disk image. Drag LimitNap into Applications.

```sh
shasum -a 256 -c LimitNap-0.6.0.dmg.sha256
```

**Homebrew.** Add the project’s tap and install the cask.

```sh
brew tap milkywebboy/limitnap https://github.com/milkywebboy/LimitNap.git
brew install --cask milkywebboy/limitnap/limitnap
```

Both methods normally place the app at `/Applications/LimitNap.app`. Open it and click the moon in your menu bar.

## First run

Click the moon in your menu bar. LimitNap starts on **ALL**, which shows usage for every account and labels each watched session with its account. Pending sessions appear first, ordered by estimated reset time. The number beside the moon is the total waiting to resume.

Each usage window fits on one line with a fixed-width bar, percentage and estimated reset time. Account tabs show the provider logo. Use **+** in the tab bar to add an account.

English is the default. From any tab, open **Settings** (gear) → **Language** and choose **English**, **日本語** or **System**. LimitNap saves your choice.

1. Select a Codex account tab to manage its sessions and pause threshold. The default profile uses your existing `~/.codex`. Read-only mode can show usage and history. It cannot stop live private turns.
2. Choose **Open shared Codex**. LimitNap opens a separate ChatGPT window for that profile. Sign in there if prompted. Refresh and check for **Shared**. Run the work you want monitored **in this window**. A normal desktop window can run a separate server even when both windows show identical history. Avoid opening the same active task in both.
3. Choose **ALL → Watched → + Manage** to search by account label or session title. Results are grouped by Codex account. From an account tab, **+ Manage** shows only that account. Each account lists up to 60 recent chats and supports up to 30 watches. Deselecting a chat cancels any pending resume.
4. Under Settings choose your pause percentage (95 by default). Turn **Auto** on for that account only after reviewing permissions. Check the displayed account before enabling it. By default checks run 15 seconds after a monitored scan finishes, otherwise 90 seconds. Leave both apps open and the Mac awake.
5. Use the session menu to cancel monitoring or manually interrupt and unwatch a running session. A manual stop never schedules a resume. Settings also offers launch at login.

Right-click or Control-click the moon for **Open Settings**, **Check for Updates** or **Quit**. Closing the panel keeps monitoring active. Update checks run only when requested. They compare your installed version with public GitHub releases, including pre-releases. You can open the release page to review a new version. LimitNap never installs it automatically.

For another Codex account, choose **+ → Codex**, enter an alias and create a separate Codex home or select an existing trusted one. Open that profile's shared window and sign in to the corresponding account. LimitNap checks both user and workspace identities. It never moves a task to another account to use its allowance. Account changes block automatic actions until you review them. Removing a profile leaves its local Codex data intact.

### Watch an earlier session in another Codex home

1. Choose the account that owns the conversation. In **+ Manage → Other local history**, click **+** beside a session. You can also do this directly on an empty account tab.
2. Turn on **Auto** for the owning account. Its threshold and resume prompt apply to this watch. Adding a watch never starts an idle or completed conversation.
3. Use the **original shared Codex window** shown on the row. The same user and workspace must be signed in there. If that window uses a different account, the watch waits. LimitNap never switches accounts or moves the conversation. Keep the source profile's existing binding. Changing the login in that window pauses automatic control for its previous account until you switch back.

LimitNap checks the local `state_5.sqlite` indexes of your other configured Codex homes in read-only mode. It lists up to 60 recent top-level conversations matching both creator IDs. For a watch it remembers the original profile and thread ID, checks the creator again and asks that home's shared server to verify the session before acting. Missing or locked indexes, a different login, or a private server suspend control. Remove the watch before removing or rebinding its source profile.

## Add instructions for a Codex resume

On a watched session, click the pencil or choose **… → Resume prompt…**. Enter up to 4,000 Unicode code points and click **Save**. LimitNap appends your instructions to the standard continuation when the session resumes. **Avoid secrets. LimitNap saves these instructions locally as plain text.**

By default, the instructions apply only to the next automatic resume. LimitNap clears them when Codex confirms the new turn or if you start a new turn manually while waiting. Select **Use on every resume** to keep them. Choose **Clear → Save** to return to the standard continuation.

## How recovery works

- LimitNap checks every reported Codex usage window, including a single weekly window. When any reaches the configured threshold, it requests interruption of an active selected turn and verifies the result. An interrupt does not roll back commands or external side effects.
- Already stopped? Select the session **while the usage window is exhausted**. A latest failed turn with structured `usageLimitExceeded` or `rateLimitExceeded` and supporting quota evidence can be adopted. Old errors found only after a reset require review.
- The reset time is an estimate. Before resuming, LimitNap verifies that every blocked window has recovered, all relevant usage readings are below the threshold, the identity and turn still match, and Codex explicitly allows ordinary usage.
- **Manual resets** can bring an already pending session back early. For each window that resets early, usage must drop to at most 5% and at most one quarter of the recorded blocking percentage. Its reset time must still be in the future and unchanged or later. At 0% usage, an explicit `resetsAt: null` also qualifies. LimitNap requires two consistent checks 10–120 seconds apart. It never redeems a reset for you.
- The app starts a new turn in the original thread. This consumes usage and runs with the session’s existing permissions. No approvals are granted. Pending input, queued messages, changed turns and paused Goals prevent automatic continuation. Goal reactivation is outside this release.
- The app writes a local journal before each interruption or continuation. If the outcome is unclear, check Codex manually before removing and re-adding the watch. This avoids blind retries. A second process cannot update the same journal concurrently.

## Review a failed resume

When a Codex usage window next reaches 100% or more, LimitNap flags a watched session only if its last automatic resume failed and no new turn has started since. The 95% pause threshold alone does not trigger a review. If Codex never confirms the outcome, check the conversation manually.

Click the moon once to clear the red dot. The amber triangle stays beside each flagged session in **Watched**. After checking the conversation in Codex, click its triangle and choose **Mark reviewed**. This keeps the watch and sends no message.

## Claude Code

Claude Code support is optional and **display only**. It works independently of Codex. LimitNap cannot pause or resume Claude Code.

Choose **+ → Claude Code** and enter a label. Use the default `~/.claude` or select the existing directory specified by `CLAUDE_CONFIG_DIR`, then click **Add account**.

Merge the following field into that directory’s `settings.json`, preserving all existing settings. The example uses the `make install` location. **For a DMG or Homebrew install, replace `$HOME/Applications/LimitNap.app` with `/Applications/LimitNap.app`** or use the actual location if you moved the app.

If you already use a [Claude Code status line](https://code.claude.com/docs/en/statusline), keep it and pass the same JSON input to the command below from your script, discarding the command’s output.

```json
{
  "statusLine": {
    "type": "command",
    "command": "/usr/bin/python3 -I -B \"$HOME/Applications/LimitNap.app/Contents/Resources/limitnap/claude.py\""
  }
}
```

After the first response, Claude Code may report 5-hour and 7-day limits. The adapter caches only the numeric usage percentages, reset times and time of the reading. LimitNap hides readings older than 15 minutes.

## Transport and privacy

The app uses [Codex App Server](https://learn.chatgpt.com/docs/app-server). For a dedicated window, it sets a process-local CLI path to [desktop-bridge](desktop-bridge). The adapter forwards the desktop's JSON lines to its own Codex server over a private Unix socket and preserves the launch arguments apart from the transport. No TCP listener, terminal profile edits or global CLI replacement. A compatible shared daemon is also supported. This integration depends on version-specific desktop startup flags and experimental RPC methods. If the bridge is unavailable, keep Auto off and use the read-only panel.

Codex handles sign-in. LimitNap's state file stores profile paths, labels, account identifiers, watched titles, turn IDs and reset state under `~/Library/Application Support/LimitNap/`. Codex-managed homes and window data may contain credentials and history. Do not share that directory, raw session logs or screenshots of real accounts. LimitNap has no analytics service. Normal Codex network activity still applies.

To uninstall, disable login launch, turn off Auto, finish work in shared windows, close them and quit LimitNap. Remove any LimitNap command you added to the Claude Code status line. For Homebrew, run `brew uninstall --cask milkywebboy/limitnap/limitnap`. For a DMG or source install, move the app to Trash. Your original Codex install stays intact. Keep the profile data until you have backed up anything needed.

## Verification

```sh
make test       # isolated policy, state and transport tests
make smoke      # real Codex server, disposable home and local HTTP model fixture
make preview    # render sample English and Japanese panels
```

Tested on Apple Silicon, macOS 27.0.1, ChatGPT 26.1218.102019 and Codex CLI 0.180.0-alpha.5.1. The smoke test exercises real interrupt and resume operations plus a simulated HTTP 429. Account identity, quota, clock and model responses are fixtures. Live subscription resets, simultaneous paid accounts and every future desktop version are not covered.

Inspired by [Codex Relay](https://github.com/Ian688/codex-relay) and [CodexBar](https://github.com/steipete/CodexBar). Built with Codex assistance. LimitNap is unaffiliated with OpenAI or Anthropic. [MIT license](LICENSE) · [Provider logos and attribution](NOTICE).

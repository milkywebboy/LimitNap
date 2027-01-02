# LimitNap

**Automatically resume OpenAI Codex tasks in the same chat after a usage reset.**

LimitNap is a macOS menu bar app. Pick a conversation and set a usage threshold (95% by default). LimitNap asks Codex to pause at that threshold, then waits for your allowance to recover. It checks the account, workspace and latest turn before sending a new prompt in that chat.

[**Install on Mac**](#install-on-mac) · [Try the offline demo](#try-the-offline-demo) · [First run](#first-run) · [Usage limits](#codex-usage-limit-messages) · [日本語ガイド](docs/ja.md) · [Website](https://dev.milkywebboy.chatgpt.site/limitnap/?lang=en)

![Sample session. LimitNap pauses API tests at 95%, waits past the estimated reset and resumes in the same chat once usage drops to 0%.](docs/resume.gif)

**What should Codex do first when it resumes?** Add a [one-time instruction](#add-instructions-for-a-codex-resume) like “Check the last test result before rerunning anything.”

Want to try it on your next long task? [Star LimitNap on GitHub](https://github.com/milkywebboy/LimitNap) to find it again.

## Try the offline demo

Run the [same pause and resume logic as the app](limitnap/policy.py) with sample data. After cloning, the demo needs only Python 3.9+ and makes no network calls. It never opens Codex, reads your chats or uses your allowance.

```sh
git clone --depth 1 --branch main https://github.com/milkywebboy/LimitNap.git LimitNap-demo
python3 -I -B LimitNap-demo/scripts/demo.py
```

If you already have `main` checked out, run `make demo` in the project folder.

At 08:00 the estimated reset arrives, but usage still reads 95%. LimitNap waits. At 08:00:15 the sample shows a new window at 0%, so the same chat can resume. [See all recovery rules](#how-recovery-works).

## Install on Mac

**[Experimental v0.6.0](https://github.com/milkywebboy/LimitNap/releases/tag/v0.6.0) · [MIT](LICENSE) · English and Japanese.** Auto is off by default. Start with a test chat and keep your Mac awake with LimitNap and the shared Codex window open. Usage reports can lag and credits can still be spent.

- macOS 13 or later. For Codex we recommend Apple silicon and macOS 14 or later.
- A compatible ChatGPT desktop app with Codex at `/Applications/ChatGPT.app`.
- Xcode Command Line Tools with `/usr/bin/python3` (3.9+) for every install method.

### DMG and Homebrew

The universal binary is ad hoc signed, has no Developer ID signature, and has not been notarized by Apple. macOS may block it. If that happens, review the source and [build locally](#build-on-your-mac).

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

### Build on your Mac

Building from source also uses Git, Make and Swift. No pip or npm packages are needed.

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

## First run

Click the moon in your menu bar. LimitNap starts on **ALL**, which shows usage for every account and labels each watched session with its account. Pending sessions appear first, ordered by estimated reset time. The number beside the moon is the total waiting to resume.

The panel shows usage and estimated reset times for each account. Use **+** to add an account. [Claude Code](#claude-code) is optional and supports usage display only.

<details>
<summary>See the multi-account panel with sample data</summary>

<img src="docs/menu.png" width="375" alt="The ALL tab with two accounts, two pending chats and a failed resume to review.">

</details>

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

## Codex usage limit messages

If Codex stops at a usage limit, check **Settings → Usage** for the affected window and reset time. These are examples from the Japanese interface. The times vary by account.

> 利用制限に達しました。続行するにはプランをアップグレードするか、クレジットを追加してください。または15:21にもう一度お試しください。

> 利用上限に達したため、15:18まで利用できません 続けるには使用量上限を引き上げてください。使用量がリセットされるまでは、新しい即時チャットを始めることもできます。

**[日本語で対処法を読む](docs/ja.md#codex-の利用制限に達したときの対処法)**

- **Continue manually.** Once usage is available, check the last result in the original chat. If work stopped, ask Codex to continue from the first unfinished step.
- **Still blocked after the displayed time?** Check other limits, including the weekly window. If all have reset, see [OpenAI’s usage guidance](https://help.openai.com/en/articles/11369540-using-codex-with-your-chatgpt-plan).
- **Resume automatically on Mac.** [Open shared Codex](#first-run) with the original account and workspace. Watch the affected chat while the quota is exhausted. On v0.6.0, enable **Auto** for that account. Keep the Mac awake with LimitNap and the shared Codex window open. Unwatch before taking over manually.

LimitNap checks [reported usage and the latest turn](#how-recovery-works). The displayed text and time alone never trigger a resume. LimitNap cannot raise limits or purchase credits. Continuing uses quota.

## How recovery works

- LimitNap checks every reported Codex usage window, including a single weekly window. When any reaches the configured threshold, it requests interruption of an active selected turn and verifies the result. An interrupt does not roll back commands or external side effects.
- Already stopped? Select the session **while the usage window is exhausted**. A latest failed turn with structured `usageLimitExceeded` or `rateLimitExceeded`, a recorded completion time within the current usage window, and supporting quota evidence can be adopted. If the completion time is unavailable or the error is old, review it manually.
- The reset time is an estimate. Before resuming, LimitNap verifies that every blocked window has recovered, all relevant usage readings are below the threshold, the identity and turn still match, and Codex explicitly allows ordinary usage.
- **Manual resets** can bring an already pending session back early. For each window that resets early, usage must drop to at most 5% and at most one quarter of the recorded blocking percentage. Its reset time must still be in the future and unchanged or later. At 0% usage, an explicit `resetsAt: null` also qualifies. LimitNap requires two consistent checks 10–120 seconds apart. It never redeems a reset for you.
- The app starts a new turn in the original thread. This consumes usage and runs with the session’s existing permissions. No approvals are granted. Pending input, queued messages, changed turns and paused Goals prevent automatic continuation. Goal reactivation is outside this release.
- The app writes a local journal before each interruption or continuation. If the outcome is unclear, check Codex manually before removing and re-adding the watch. This avoids blind retries. A second process cannot update the same journal concurrently.

Engineering notes in Japanese with English summaries cover [how to confirm an early reset](https://dev.milkywebboy.chatgpt.site/notes/recovery) and [how to avoid duplicate prompts after a lost reply](https://dev.milkywebboy.chatgpt.site/notes/replay).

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

[Report a problem](https://github.com/milkywebboy/LimitNap/issues) with your macOS, LimitNap and ChatGPT versions, the steps you took and what you expected. Omit account details, private prompts and raw logs.

Inspired by [Codex Relay](https://github.com/Ian688/codex-relay) and [CodexBar](https://github.com/steipete/CodexBar). Built with Codex assistance. LimitNap is unaffiliated with OpenAI or Anthropic. [MIT license](LICENSE) · [Provider logos and attribution](NOTICE).

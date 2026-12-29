import SwiftUI
import AppKit

private struct Chip: View {
    let text: String
    let color: Color
    var body: some View {
        Text(text).font(.system(size: 11, weight: .semibold)).foregroundColor(color)
            .padding(.horizontal, 8).padding(.vertical, 4)
            .background(color.opacity(0.12), in: Capsule())
    }
}

struct Panel: View {
    static let size = NSSize(width: 408, height: 524)
    @ObservedObject var model: PanelModel
    @State private var search = ""
    @State private var label = ""
    @State private var confirm = ""
    @State private var target = ""
    @State private var provider = "codex"
    @State private var editingPrompt: WatchedSession?
    @State private var activeHome: String?
    @State private var actionProfile: String?
    var p: Profile? { model.current }

    private func ask(_ name: String, _ id: String = "", profile: String? = nil) {
        actionProfile = profile ?? model.selected
        target = id
        confirm = name
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            header
            Divider()
            if !model.error.isEmpty { warning(model.error) }
            if model.page == "add" {
                addPanel
            } else if model.page == "prompt", let editingPrompt {
                ResumePromptEditor(model: model, item: editingPrompt)
            } else if model.page == "settings" {
                settings(p)
            } else if model.page == "pick", let p {
                picker(p)
            } else if !model.profiles.isEmpty {
                accountTabs
                if let p {
                    if p.isClaude { claudePanel(p) } else { home(p) }
                } else { overview }
            } else {
                Spacer()
                Text(tr("Reading Codex usage…", "利用状況を取得中…")).foregroundStyle(.secondary).frame(maxWidth: .infinity)
                Spacer()
            }
        }
        .environment(\.locale, Locale(identifier: model.language.japaneseUI ? "ja" : "en"))
        .tint(accent)
        .frame(width: Self.size.width, height: Self.size.height)
        .onChange(of: model.page) { if $0 != "prompt" { editingPrompt = nil } }
        .background(Color(nsColor: .windowBackgroundColor))
        .alert(isPresented: Binding(get: { !confirm.isEmpty }, set: { if !$0 {confirm = ""} })) {
            let values: [String: (String,String,String)] = [
                "enable": (tr("Enable automatic control?", "自動制御を有効にしますか？"),
                           tr("Only watched sessions are eligible. Resuming starts a new turn with existing permissions. Usage can lag and credits can still be spent.",
                              "監視中の会話のみ対象です。再開時は元の権限で新しいターンを実行します。残量の反映に遅れがあるためクレジットを消費する可能性があります。"),
                           tr("Enable", "有効にする")),
                "remove": (tr("Remove account from LimitNap?", "このアカウントを一覧から削除しますか？"),
                           tr("Monitoring stops. Local Codex data and sign-in are kept.", "監視を終了します。Codex のデータとログインは保持されます。"),
                           tr("Remove", "削除")),
                "rebind": (tr("Bind the current login?", "現在のログイン先に変更しますか？"),
                           tr("Clears all watched sessions and pending resumes in this profile.", "このプロファイルの監視設定と再開予約をすべて解除します。"),
                           tr("Rebind", "変更")),
                "stop": (tr("Stop this session?", "この会話を停止しますか？"),
                         tr("Interrupts the current turn and removes its watch. No automatic resume.", "現在のターンを中断し、監視を解除します。自動再開しません。"),
                         tr("Stop", "停止")),
                "launch": (tr("Open a shared window?", "共有接続で起動しますか？"),
                           tr("Starts the local Codex daemon for this profile and a separate ChatGPT window. Existing windows stay open. Sign in with the intended account.",
                              "このプロファイル用にローカルの Codex サーバーと別の ChatGPT ウィンドウを開きます。元の画面はそのままです。対象アカウントでログインしてください。"),
                           tr("Open", "開く"))
            ]
            let op = confirm
            let info = values[op] ?? ("","","")
            return Alert(title: Text(info.0), message: Text(info.1), primaryButton: .default(Text(info.2)) {
                if op == "enable" { model.send("settings", ["enabled":true], profile:actionProfile) }
                else { model.send(op, ["thread":target], profile:actionProfile) }
                model.page = "home"
            }, secondaryButton: .cancel(Text(tr("Cancel", "キャンセル"))))
        }
    }

    private var header: some View {
        HStack(spacing: 9) {
            if model.page == "home" {
                Image(nsImage: emblem(32))
                Text("LimitNap").font(.system(size: 19, weight: .bold, design: .rounded))
            } else {
                Button { model.page = "home" } label: {Image(systemName: "chevron.backward").frame(width: 26,height: 26)}
                    .buttonStyle(.plain)
                Text(model.page == "pick" ? tr("Choose sessions", "監視する会話") :
                     model.page == "prompt" ? tr("Resume prompt", "再開時のプロンプト") :
                     model.page == "add" ? tr("Add account", "アカウントを追加") :
                        tr("Settings", "設定")).font(.headline)
            }
            Spacer()
            if model.busy { ProgressView().controlSize(.small) }
            else {
                Button { model.send("poll") } label: { Image(systemName: "arrow.clockwise").frame(width: 24,height: 24) }
                    .buttonStyle(.plain).help(tr("Check now", "今すぐ確認")).disabled(model.demo)
            }
            if model.page == "home" {
                Button { label = p?.label ?? ""; model.page = "settings" } label: { Image(systemName: "gearshape").frame(width: 24,height: 24) }
                    .buttonStyle(.plain).help(tr("Settings", "設定"))
            }
        }.padding(.horizontal, 18).frame(height: 60)
    }

    private func warning(_ text: String) -> some View {
        Label(text, systemImage: "exclamationmark.triangle")
            .font(.caption).foregroundColor(.orange).padding(.horizontal, 16).padding(.top, 8)
    }

    private func tab(_ title: String, id: String?, provider: String? = nil, usage: Double? = nil) -> some View {
        let selected = id == model.selected
        return Button { model.selected = id } label: {
            HStack(spacing: 5) {
                if let provider { ProviderLogo(provider: provider) }
                Text(title).lineLimit(1).truncationMode(.tail).frame(maxWidth: 130)
                    .fixedSize(horizontal: true, vertical: false)
                if let usage {
                    Text(String(format: "%.0f%%", usage)).font(.system(size: 10.5, weight: .medium)).monospacedDigit().opacity(0.85)
                }
            }
            .font(.system(size: 12, weight: .semibold))
            .padding(.horizontal, 10).frame(height: 30)
            .foregroundColor(selected ? .white : .primary)
            .background(selected ? accent : Color.secondary.opacity(0.10), in: Capsule())
            .contentShape(Capsule())
        }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : [])
    }

    private var accountTabs: some View {
        HStack(spacing: 6) {
            tab("ALL", id: nil)
            ScrollViewReader { proxy in
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(model.profiles) { a in
                            tab(a.label, id: a.id, provider: a.provider ?? "codex", usage: a.windows.map(\.usedPercent).max()).id(a.id)
                        }
                    }
                }
                .onChange(of: model.selected) { id in
                    if let id { proxy.scrollTo(id) }
                    else if let first = model.profiles.first { proxy.scrollTo(first.id, anchor: .leading) }
                }
                .onAppear { if let id = model.selected { proxy.scrollTo(id) } }
            }
            Button { label = ""; activeHome = nil; provider = "codex"; model.page = "add" } label: {
                Image(systemName: "plus").font(.body.bold()).frame(width: 30,height: 30)
                    .background(Color.secondary.opacity(0.10), in: Circle())
            }.buttonStyle(.plain).help(tr("Add account", "アカウントを追加"))
        }.frame(height: 30).padding(.horizontal, 17).padding(.top, 14).padding(.bottom, 12)
    }

    private var overview: some View {
        let sessions = WatchedSession.ordered(model.profiles)
        return ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                VStack(spacing: 0) {
                    ForEach(model.profiles) { account in
                        if account.id != model.profiles.first?.id { Divider() }
                        accountSummary(account)
                    }
                }.padding(.horizontal, 14)
                    .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 15))
                    .overlay(RoundedRectangle(cornerRadius: 15).stroke(Color.secondary.opacity(0.13)))

                HStack(spacing: 6) {
                    Text(tr("Watched", "監視中")).font(.headline)
                    Text("\(sessions.count)").foregroundStyle(.secondary).font(.subheadline)
                    Spacer()
                    if model.count > 0 {
                        Chip(text: tr("\(model.count) pending", "再開待ち \(model.count) 件"), color: accent)
                    }
                }.padding(.horizontal, 4).padding(.top, 17).padding(.bottom, 5)
                if sessions.isEmpty {
                    emptyState(all: true).padding(.vertical, 28)
                } else {
                    LazyVStack(spacing: 0) {
                        ForEach(sessions) { item in
                            row(item.chat, profile: item.profile, showAccount: true)
                        }
                    }.padding(.horizontal, 3)
                }
            }.padding(.horizontal, 16).padding(.bottom, 8)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func accountSummary(_ a: Profile) -> some View {
        Button { model.selected = a.id } label: {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 7) {
                    Text(a.label).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                    Spacer()
                    if a.isClaude {
                        Chip(text: a.windows.isEmpty ? tr("Waiting for data", "データ待ち") : tr("Read only", "読み取り専用"), color: .secondary)
                    } else if a.error != nil || a.windows.isEmpty {
                        Chip(text: a.error == "sign-in" ? tr("Sign in", "要ログイン") : tr("Check account", "要確認"), color: amber)
                    } else if !a.live {
                        Chip(text: tr("Read only", "読み取り専用"), color: .secondary)
                    } else {
                        Chip(text: a.enabled ? tr("Auto on", "自動制御オン") : tr("Auto off", "自動制御オフ"),
                             color: a.enabled ? green : .secondary)
                    }
                    Image(systemName: "chevron.right").font(.caption.bold()).foregroundStyle(.secondary)
                }
                ForEach(Array(a.windows.enumerated()), id: \.offset) { _, w in
                    HStack(spacing: 9) {
                        Text(w.label).frame(minWidth: 45, alignment: .leading)
                        meter(w, threshold: a.isClaude ? 100 : a.threshold)
                        Text(String(format: "%.0f%%", w.usedPercent)).font(.system(size: 10, weight: .medium))
                            .foregroundColor(w.usedPercent >= Double(a.isClaude ? 100 : a.threshold) ? amber : .primary)
                        Text(dateText(w.resetsAt)).foregroundStyle(.secondary)
                            .help(tr("Estimated reset", "リセット予定"))
                    }.font(.caption).monospacedDigit().lineLimit(1)
                }
            }.padding(.vertical, 11).contentShape(Rectangle())
        }.buttonStyle(.plain).help(tr("View ", "このアカウントを表示 ") + a.label)
    }

    private func emptyState(all: Bool) -> some View {
        VStack(spacing: 9) {
            Image(nsImage: emblem(28, template: true)).foregroundColor(accent)
            Text(tr("No sessions selected", "監視する会話がありません")).font(.headline)
            Text(all ? tr("Select an account to manage sessions.", "アカウントを選択して会話を追加できます。")
                     : tr("Choose sessions to watch for a reset.", "「会話を選ぶ」から対象を追加できます。"))
                .foregroundStyle(.secondary).font(.callout)
        }.frame(maxWidth: .infinity)
    }

    private func claudePanel(_ p: Profile) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                ProviderLogo(provider: "claude")
                Text("Claude Code").font(.headline)
                Spacer()
                Chip(text: tr("Read only", "読み取り専用"), color: .secondary)
            }
            ForEach(Array(p.windows.enumerated()), id: \.offset) { _, w in
                usage(w, threshold: 100)
            }
            if let err = p.error {
                Text(model.message(err)).foregroundStyle(.secondary)
            }
            Divider()
            Text(tr("Usage comes from the Claude Code status line. LimitNap does not control Claude Code sessions or change your settings.",
                    "Claude Code のステータスラインから使用率を取得します。Claude Code の会話の自動制御や設定の変更は行いません。"))
                .fixedSize(horizontal: false, vertical: true)
            Link(tr("Connect the status line", "ステータスラインの連携方法"),
                 destination: URL(string: tr("https://github.com/milkywebboy/LimitNap#claude-code",
                                              "https://github.com/milkywebboy/LimitNap/blob/main/docs/ja.md#claude-code"))!)
            Spacer()
        }.padding(.horizontal, 20).padding(.top, 12)
    }

    private func home(_ p: Profile) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: 12) {
                HStack {
                    Text(p.display).font(.system(size: 13, weight: .semibold)).lineLimit(1)
                        .help([p.email,p.workspace].compactMap{$0}.joined(separator: " · "))
                    Spacer()
                    Chip(text: p.live ? tr("Shared", "共有接続") : tr("Read only", "読み取り専用"), color: p.live ? green : .secondary)
                }
                ForEach(Array(p.windows.enumerated()),id:\.offset) { _,w in
                    usage(w, threshold: p.threshold)
                }
                if let err = p.error {
                    Text(model.message(err)).font(.caption).foregroundColor(.orange).lineLimit(2)
                }
                HStack {
                    if !p.live {
                        Button(tr("Open shared Codex…", "共有接続で開く…")) { ask("launch") }
                            .disabled(model.busy || model.demo).controlSize(.small)
                    } else {
                        Text(tr("Pause at \(p.threshold)%", "\(p.threshold)% 以上で停止")).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    controls(p)
                }
            }.padding(14).background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 15))
                .overlay(RoundedRectangle(cornerRadius: 15).stroke(Color.secondary.opacity(0.13)))
                .padding(.horizontal, 16)

            HStack(spacing: 6) {
                Text(tr("Watched", "監視中")).font(.headline)
                Text("\(p.watched.count)").foregroundColor(.secondary).font(.subheadline)
                Spacer()
                Button { search = ""; model.page = "pick" } label: {
                    Label(tr("Manage", "会話を選ぶ"), systemImage: "plus")
                }.buttonStyle(.plain).foregroundColor(accent).disabled(model.busy)
            }.padding(.horizontal, 20).padding(.top, 17).padding(.bottom, 8)
            if p.watched.isEmpty {
                Spacer()
                emptyState(all: false)
                Spacer()
            } else {
                ScrollView {
                    LazyVStack(spacing: 0) {
                        ForEach(WatchedSession.ordered([p])) { item in
                            row(item.chat, profile: p)
                        }
                    }.padding(.horizontal, 19)
                }
            }
        }.frame(maxHeight:.infinity,alignment:.top)
    }

    private func controls(_ p: Profile) -> some View {
        Toggle(tr("Auto", "自動制御"), isOn: Binding(get:{p.enabled}, set: {
            if $0 { ask("enable") } else { model.send("settings",["enabled":false]) }
        })).toggleStyle(.switch).controlSize(.small)
            .disabled(model.busy || (!p.enabled && (!p.live || p.error != nil)) || model.demo)
    }

    private func usage(_ w: WindowUsage, threshold: Int) -> some View {
        let hot = w.usedPercent >= Double(threshold)
        return VStack(spacing: 7) {
            HStack(alignment:.lastTextBaseline) {
                Text(w.label).font(.callout)
                Text(String(format:"%.0f%%",w.usedPercent)).font(.system(size: 16,weight:.semibold,design:.rounded))
                    .foregroundColor(hot ? amber : .primary).monospacedDigit()
                Spacer()
                Text(tr("Resets ", "リセット ") + dateText(w.resetsAt)).foregroundStyle(.secondary).font(.caption)
            }
            meter(w, threshold: threshold)
        }
    }

    private func meter(_ w: WindowUsage, threshold: Int) -> some View {
        GeometryReader { g in
            ZStack(alignment:.leading) {
                Capsule().fill(Color.secondary.opacity(0.15))
                Capsule().fill(w.usedPercent >= Double(threshold) ? amber : accent)
                    .frame(width:g.size.width * min(1, max(0,w.usedPercent / 100)))
                Capsule().fill(Color.primary.opacity(0.8)).frame(width: 2,height: 12)
                    .offset(x: max(0, g.size.width - 2) * Double(threshold) / 100)
            }.frame(height: 8)
        }.frame(height: 8)
    }

    private func row(_ c: Chat, profile p: Profile, showAccount: Bool = false) -> some View {
        HStack(spacing: 10) {
            let tint: Color = c.pending ? accent : c.running ? green : .secondary
            Image(systemName: c.pending ? "clock.arrow.circlepath" : c.running ? "waveform" : "bubble.left")
                .foregroundColor(tint).frame(width: 30,height: 30).background(tint.opacity(0.11),in: Circle())
            VStack(alignment:.leading,spacing: 4) {
                HStack(spacing: 7) {
                    Text(c.name).font(.system(size: 13, weight:.medium)).lineLimit(1).truncationMode(.middle)
                    if showAccount {
                        Text(p.label).font(.caption.weight(.medium)).foregroundColor(accent)
                            .lineLimit(1).frame(maxWidth: 100, alignment: .leading).fixedSize(horizontal: true, vertical: false)
                    }
                }
                HStack(spacing: 6) {
                    Text(c.detail)
                    if c.pending && !["confirming-reset", "ready-resume", "cooldown"].contains(c.reason ?? ""), let eta = c.eta {
                        Text("·")
                        Text(tr("Est. ", "再開見込 ") + dateText(eta)).monospacedDigit()
                    }
                }.foregroundStyle(.secondary).font(.caption).lineLimit(1)
            }
            Spacer()
            Button {
                editPrompt(c, profile: p)
            } label: {
                Image(systemName: c.resumePrompt == nil ? "square.and.pencil" : "text.bubble.fill")
                    .font(.system(size: 14)).frame(width: 22, height: 24)
                    .foregroundColor(c.resumePrompt == nil ? .secondary : accent)
            }
            .buttonStyle(.plain).disabled(model.busy || c.reason == "verify")
            .accessibilityLabel(tr("Resume prompt", "再開時のプロンプト"))
            .help(c.resumePrompt == nil ? tr("Add resume prompt", "再開時のプロンプトを追加") :
                    tr("Edit resume prompt", "再開時のプロンプトを編集"))
            Menu {
                Button(tr("Resume prompt…", "再開時のプロンプト…")) {
                    editPrompt(c, profile: p)
                }.disabled(c.reason == "verify")
                if p.id == "default" {
                    Button(tr("Open in Codex", "Codex で開く")) {
                        if UUID(uuidString:c.id) != nil, let url = URL(string: "codex://threads/" + c.id) {
                            NSWorkspace.shared.open(url)
                        }
                    }
                }
                Button(tr("Copy session ID", "セッションIDをコピー")) {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(c.id, forType:.string)
                }
                if c.running && p.live {
                    Button(tr("Stop and unwatch…", "停止して監視から外す…")) { ask("stop", c.id, profile: p.id) }
                }
                Button(c.pending ? tr("Cancel resume and unwatch", "再開予約と監視を解除") : tr("Unwatch", "監視を解除")) {
                    model.send("unwatch", ["thread":c.id], profile: p.id)
                }
            } label: {Image(systemName:"ellipsis.circle").font(.title3)}
                .menuStyle(.borderlessButton).menuIndicator(.hidden).frame(width: 26)
                .disabled(model.busy || model.demo)
        }.padding(.vertical, 10).help(c.name)
    }

    private func editPrompt(_ c: Chat, profile p: Profile) {
        editingPrompt = WatchedSession(profile: p, chat: c)
        model.page = "prompt"
    }

    private func picker(_ p: Profile) -> some View {
        VStack(alignment:.leading, spacing: 10) {
            TextField(tr("Search recent sessions", "最近の会話を検索"), text:$search)
                .textFieldStyle(.roundedBorder)
            Text(tr("Selected sessions can be paused and resumed when Auto is on.", "自動制御がオンのとき、選択した会話が停止・再開の対象になります。"))
                .font(.caption).foregroundStyle(.secondary)
            ScrollView {
                LazyVStack(alignment:.leading,spacing: 0) {
                    ForEach(p.sessions.filter{search.isEmpty || $0.name.localizedCaseInsensitiveContains(search)}) { c in
                        Button { model.send(c.watched ? "unwatch" : "watch", ["thread":c.id]) } label: {
                            HStack {
                                Image(systemName:c.watched ? "checkmark.circle.fill" : "circle").foregroundColor(c.watched ? accent : .secondary)
                                Text(c.name).lineLimit(1).truncationMode(.middle)
                                Spacer()
                                if c.running { Chip(text:tr("Active", "実行中"),color:green) }
                            }.padding(.vertical,9).contentShape(Rectangle())
                        }.buttonStyle(.plain).disabled(model.busy || model.demo).help(c.name)
                        Divider()
                    }
                }
            }
            HStack { Text(tr("Up to 60 recent chats", "最近の会話 最大60件")).foregroundStyle(.secondary).font(.caption)
                Spacer()
                Button(tr("Done", "完了")) { model.page = "home" }.buttonStyle(.borderedProminent)
            }
        }.padding(18)
    }

    private func settings(_ p: Profile?) -> some View {
        Form {
            Section {
                Picker(tr("Language", "言語"), selection: Binding(get: { model.language }, set: { model.setLanguage($0) })) {
                    Text("English").tag(AppLanguage.english)
                    Text("日本語").tag(AppLanguage.japanese)
                    Text(tr("System", "システム")).tag(AppLanguage.system)
                }.pickerStyle(.segmented)
                Toggle(tr("Open at login", "ログイン時に開く"), isOn:Binding(get:{model.login},set:{_ in model.loginToggle()})).disabled(model.demo)
            }
            if let p {
                accountSettings(p)
            } else {
                Section(tr("Account settings", "アカウント設定")) {
                    ForEach(model.profiles) { account in
                        Button {
                            label = account.label
                            model.selected = account.id
                        } label: {
                            HStack {
                                Text(account.label).lineLimit(1)
                                Spacer()
                                Text(account.isClaude ? tr("Read only", "読み取り専用") :
                                     tr("Pause at ", "停止条件 ") + String(account.threshold) + "%").foregroundStyle(.secondary)
                                Image(systemName: "chevron.right").foregroundStyle(.secondary)
                            }.contentShape(Rectangle())
                        }.buttonStyle(.plain)
                    }
                }
            }
            Text(tr("Automatic checks run every 15 seconds after each scan. Usage reporting can lag. Credits may still be spent.", "自動制御時は確認完了から15秒後に再確認します。利用状況の反映に遅れがあるため、クレジットを消費する場合があります。"))
                .font(.caption).foregroundStyle(.secondary)
        }.formStyle(.grouped)
    }

    private func accountSettings(_ p: Profile) -> some View {
        Section(p.display) {
            TextField(tr("Label", "表示名"), text:$label).onSubmit { model.send("settings", ["label":label]) }
            Button(tr("Save name", "表示名を保存")) { model.send("settings",["label":label]) }
            if !p.isClaude {
                Picker(tr("Pause at", "停止する使用率"),selection: Binding(get:{p.threshold}, set:{model.send("settings",["threshold":$0])})) {
                    ForEach(1...100,id:\.self) { n in Text("\(n)%").tag(n) }
                }
                controls(p)
                Button(tr("Open shared Codex…", "共有接続で開く…")) { ask("launch") }
                if p.error == "identity-mismatch" && !p.enabled {
                    Button(tr("Bind new login…", "ログイン先の変更…")) { ask("rebind") }
                }
            }
            if p.id != "default" {
                Button(tr("Remove account…", "一覧から削除…"),role:.destructive) { ask("remove") }
            }
        }.disabled(model.busy || model.demo)
    }

    private var addPanel: some View {
        VStack(alignment:.leading,spacing:18) {
            Picker(tr("Provider", "サービス"), selection: $provider) {
                Text("Codex").tag("codex")
                Text("Claude Code").tag("claude")
            }.pickerStyle(.segmented)
                .onChange(of: provider) { _ in activeHome = nil }
            HStack(spacing: 8) {
                ProviderLogo(provider: provider)
                Text(provider == "claude" ? tr("Claude Code usage", "Claude Code の利用状況") :
                     tr("Keep accounts separate", "アカウント別に管理")).font(.title3.bold())
            }
            Text(provider == "claude" ?
                 tr("Read-only. Use ~/.claude or select an existing CLAUDE_CONFIG_DIR. To show usage, connect the optional status line after adding this account.",
                    "表示専用です。~/.claude または既存の CLAUDE_CONFIG_DIR を指定してください。追加後にステータスラインと連携すると使用率を表示できます。") :
                 tr("Use a new local Codex home or pick an existing trusted one. Open shared Codex for that profile and sign in there. Each profile has its own watches, quota and identity check.",
                    "専用の Codex ホームを作成するか、信頼できる既存のホームを選びます。追加後に「共有接続で開く」から該当アカウントでログインしてください。利用枠と監視対象は個別に管理します。"))
                .font(.body).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
            TextField(tr("Label, e.g. Personal", "表示名（例：個人）"), text:$label).textFieldStyle(.roundedBorder)
            if let path = activeHome {
                Text(path).lineLimit(2).font(.caption)
                Button(provider == "claude" ? tr("Use ~/.claude", "~/.claude を使う") : tr("Use a new home", "新しく作成する")) { activeHome = nil }
            } else {
                Button(provider == "claude" ? tr("Choose CLAUDE_CONFIG_DIR…", "CLAUDE_CONFIG_DIR を選択…") :
                       tr("Choose an existing CODEX_HOME…", "既存の CODEX_HOME を選択…")) {
                    let chooser = NSOpenPanel()
                    chooser.canChooseDirectories = true
                    chooser.canChooseFiles = false
                    chooser.showsHiddenFiles = true
                    if chooser.runModal() == .OK { activeHome = chooser.url?.path }
                }
            }
            Button(tr("Add account", "アカウントを追加")) {
                var args = ["label":label, "provider": provider]
                if let path = activeHome { args["home"] = path }
                model.send("add",args)
                model.page = "home"
            }.buttonStyle(.borderedProminent).disabled(model.busy || model.demo || label.trimmingCharacters(in:.whitespaces).isEmpty)
            Spacer()
        }.padding(20)
    }
}

import SwiftUI
import ServiceManagement

enum AppLanguage: String {
    case english = "en", japanese = "ja", system

    static let key = "uiLanguage"
    static func preference(_ defaults: UserDefaults) -> AppLanguage {
        guard let saved = defaults.string(forKey: key) else { return .english }
        // In 0.1 an explicitly selected System was stored as an empty string.
        return saved.isEmpty ? .system : AppLanguage(rawValue: saved) ?? .english
    }

    static var current: AppLanguage = {
        if CommandLine.arguments.contains("--ja") { return .japanese }
        if CommandLine.arguments.contains("--en") { return .english }
        return preference(.standard)
    }()

    var japaneseUI: Bool {
        self == .japanese || (self == .system && Locale.preferredLanguages.first?.hasPrefix("ja") == true)
    }
}

func tr(_ en: String, _ ja: String) -> String {
    AppLanguage.current.japaneseUI ? ja : en
}

struct WindowUsage: Decodable {
    let usedPercent: Double
    let windowDurationMins: Int?
    let resetsAt: Double?
    var label: String {
        switch windowDurationMins {
        case 10080: return tr("Weekly", "週間")
        case 300: return tr("5 hours", "5時間")
        case .some(let m): return "\(m) " + tr("min", "分")
        default: return tr("Usage", "使用率")
        }
    }
}

struct Chat: Identifiable, Decodable {
    let id, name, status: String
    let watched, pending: Bool
    var reason: String?
    var eta: Double?
    var last: String?
    var at: Double?
    var resumePrompt: String?
    var repeatPrompt: Bool?
    var reviewID: String?
    var sourceProfile: String?
    var sourceLabel: String?
    var running: Bool { status == "active" }
    func sourceIssue(owner: String) -> String? {
        guard sourceProfile != nil else { return nil }
        let source = sourceLabel ?? tr("Original profile", "保存元")
        switch reason {
        case "source-account":
            return tr("Sign in as \(owner) in \(source)’s shared window", "\(source) の共有画面で \(owner) にログイン")
        case "source-offline":
            return tr("Open \(source)’s shared Codex window", "\(source) の Codex 共有画面を開いてください")
        case "source-missing":
            return tr("Can’t verify this session in \(source)", "\(source) で会話を確認できません")
        case "source-conflict":
            return tr("Already watched by \(source)", "\(source) で監視中です")
        default: return nil
        }
    }
    var detail: String {
        if reviewID != nil { return tr("Resume failed · Review", "再開失敗・要確認") }
        switch reason {
        case "verify": return tr("Check the result in Codex", "実行結果を要確認")
        case "goal-paused": return tr("Check Goal in Codex", "Goal の状態を確認")
        case "pending-input": return tr("Waiting for input", "入力・承認待ち")
        case "resumed": return tr("Resumed", "再開しました")
        case "resume-failed": return tr("Resume failed", "再開に失敗しました")
        case "private-turn": return tr("Outside shared server", "共有サーバー外で実行中")
        case "ready-interrupt": return tr("Would pause", "停止条件に該当")
        case "ready-resume": return tr("Ready to resume", "再開可能")
        case "read-only": return tr("Shared server required", "共有接続が必要")
        case "limit-reached", "waiting-reset", "cooldown": return tr("Waiting for reset", "リセット待ち")
        case "confirming-reset": return tr("Confirming reset", "利用枠の回復を確認中")
        case "usage-blocked": return tr("No included usage", "利用枠の回復待ち")
        case "not-listed", "identity-mismatch", "unverified-limit", "thread-changed",
             "state-changed", "offline", "usage-unavailable", "inspect-failed":
            return tr("Review needed", "要確認")
        default:
            if running { return tr("Running", "実行中") }
            if last == "resumed" { return tr("Resumed", "再開済み") }
            return tr("Idle", "待機中")
        }
    }
}

// A cross-home watch must include the specific profile that stores the session.
struct HistorySession: Identifiable, Decodable {
    let id, name: String
    let updatedAt: Double
    let sourceProfile, sourceLabel: String
}

struct Profile: Identifiable, Decodable {
    var id, label: String
    var enabled: Bool
    var threshold: Int
    var live: Bool
    var windows: [WindowUsage]
    var sessions: [Chat]
    var history: [HistorySession]?
    var email: String?
    var workspace: String?
    var error: String?
    var checked: Double?
    var provider: String?
    var isClaude: Bool { provider == "claude" }
    var watched: [Chat] { sessions.filter(\.watched) }
    var display: String {
        if let email = email {
            let parts = email.split(separator: "@")
            if parts.count == 2 { return String(parts[0].prefix(2)) + "•••@" + parts[1] }
        }
        return label
    }
}

struct Response: Decodable {
    var profiles: [Profile]?
    var selected: String?
    var error: String?
}

struct WatchedSession: Identifiable {
    struct ID: Hashable {
        let profile: String
        let thread: String
    }
    let profile: Profile
    let chat: Chat
    var id: ID { ID(profile: profile.id, thread: chat.id) }

    static func ordered(_ profiles: [Profile]) -> [WatchedSession] {
        profiles.flatMap { p in p.watched.map { WatchedSession(profile: p, chat: $0) } }
            .sorted { a, b in
                if a.chat.pending != b.chat.pending { return a.chat.pending }
                return (a.chat.eta ?? .infinity) < (b.chat.eta ?? .infinity)
            }
    }
}

func dateText(_ timestamp: Double?) -> String {
    guard let timestamp else { return "—" }
    let df = DateFormatter()
    df.dateFormat = "M/d HH:mm"
    return df.string(from: Date(timeIntervalSince1970: timestamp))
}

let accent = Color(red: 0.44, green: 0.36, blue: 0.91)
let green = Color(red: 0.12, green: 0.67, blue: 0.53)
let amber = Color(red: 0.93, green: 0.56, blue: 0.17)

final class PanelModel: ObservableObject {
    @Published var profiles = [Profile]()
    @Published var busy = false
    @Published var error = ""
    // nil represents ALL. It is never a Codex profile.
    @Published var selected: String?
    @Published var page = "home"
    @Published var settingsLabel = ""
    @Published private(set) var language = AppLanguage.current
    @Published var login = SMAppService.mainApp.status == .enabled
    var didUpdate: (() -> Void)?
    let demo: Bool
    private var timer: Timer?
    var current: Profile? { profiles.first { $0.id == selected } }
    var lastCheck: Double? {
        if let current { return current.checked }
        return profiles.compactMap(\.checked).max()
    }
    var count: Int { profiles.flatMap(\.watched).filter(\.pending).count }

    private static let seenKey = "seenResumeReviews"
    private var seenReviews = Set(UserDefaults.standard.stringArray(forKey: seenKey) ?? [])
    private var reviewIDs: Set<String> { Set(profiles.flatMap(\.watched).compactMap(\.reviewID)) }
    var hasUnreadReviews: Bool { !reviewIDs.isSubset(of: seenReviews) }

    func markBadgeSeen() {
        guard hasUnreadReviews else { return }
        seenReviews = reviewIDs
        if !demo { UserDefaults.standard.set(Array(seenReviews), forKey: Self.seenKey) }
        didUpdate?()
    }

    init(demo: Bool) {
        self.demo = demo
        if demo {
            let t = 1782864000.0
            profiles = [
                Profile(id: "default", label: "Studio", enabled: true, threshold: 95, live: true,
                        windows: [WindowUsage(usedPercent: 8, windowDurationMins: 300, resetsAt: t + 3600),
                                  WindowUsage(usedPercent: 100, windowDurationMins: 10080, resetsAt: t + 28800)],
                        sessions: [
                            Chat(id: "app", name: tr("Polish the settings panel", "設定画面の仕上げ"), status: "idle", watched: true, pending: true, reason: "waiting-reset", eta: t + 28800, resumePrompt: tr("Run the UI tests.", "UI テストを実行してください。")),
                            Chat(id: "api", name: tr("Add API integration tests", "API結合テストの追加"), status: "idle", watched: true, pending: true, reason: "limit-reached", eta: t + 28800),
                            Chat(id: "test", name: tr("Review the migration", "マイグレーションのレビュー"), status: "idle", watched: true, pending: false, reviewID: "sample-review")
                        ], email: "studio@example.com", checked: t),
                Profile(id: "other", label: "Personal", enabled: false, threshold: 95, live: false,
                        windows: [WindowUsage(usedPercent: 41, windowDurationMins: 300, resetsAt: t+5000)],
                        sessions: [], checked: t, provider: "claude")
            ]
        }
    }

    func message(_ text: String?) -> String {
        switch text {
        case "claude-no-usage": return tr("Waiting for Claude Code usage data.", "Claude Code の利用状況を待っています。")
        case "claude-stale": return tr("Waiting for a fresh usage update.", "新しい利用状況を待っています。")
        case "invalid-prompt": return tr("Use 4,000 characters or fewer.", "4,000 文字以内で入力してください。")
        case "not-listed", "state-changed": return tr("The session changed. Check it before retrying.", "会話の状態が変わりました。再度確認してください。")
        case "sign-in": return tr("Open this profile in Codex and sign in.", "このプロファイルを開いてログインしてください。")
        case "busy": return tr("Another check is in progress.", "別の処理が実行中です。")
        case "identity-mismatch": return tr("Account changed. Monitoring blocked.", "アカウント変更を検出。監視を保留中です。")
        case "source-in-use": return tr("Another account watches sessions stored here. Unwatch them first.",
                                         "別のアカウントがこの保存先の会話を監視中です。先にその監視を解除してください。")
        case "source-conflict": return tr("This session is already watched in another profile.", "この会話は別のプロファイルで監視中です。")
        case "invalid-home": return tr("Choose a different Codex home.", "別の Codex ホームを指定してください。")
        case "no-account": return tr("Can't verify this account.", "アカウントを確認できません。")
        case "operation-failed": return tr("Operation failed. Check your Codex installation.", "操作に失敗しました。Codex の環境を確認してください。")
        default: return text ?? ""
        }
    }

    func openSettings(account: Profile? = nil) {
        if let account { selected = account.id }
        if page != "settings" || account != nil { settingsLabel = current?.label ?? "" }
        page = "settings"
    }

    func setLanguage(_ lang: AppLanguage) {
        UserDefaults.standard.set(lang.rawValue, forKey: AppLanguage.key)
        AppLanguage.current = lang
        language = lang
        didUpdate?()
    }

    func loginToggle() {
        do {
            if login { try SMAppService.mainApp.unregister() }
            else { try SMAppService.mainApp.register() }
            login = SMAppService.mainApp.status == .enabled
            if SMAppService.mainApp.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
        } catch { self.error = error.localizedDescription }
    }

    func command(_ op: String, _ values: [String: Any], profile: String?) -> [String: Any]? {
        var body = values
        body["op"] = op
        if op != "poll" && op != "status" && op != "add" {
            guard let owner = profile ?? selected, let account = profiles.first(where: { $0.id == owner }) else { return nil }
            if account.isClaude && !(op == "remove" || (op == "settings" && Set(values.keys) == ["label"])) { return nil }
            if op == "watch-history" {
                guard let thread = values["thread"] as? String, let source = values["sourceProfile"] as? String,
                      source != owner, profiles.contains(where: { $0.id == source && !$0.isClaude }),
                      account.history?.contains(where: { $0.id == thread && $0.sourceProfile == source }) == true,
                      !account.sessions.contains(where: { $0.id == thread }) else { return nil }
            } else if ["watch", "unwatch", "stop", "prompt", "reviewed"].contains(op) {
                guard let thread = values["thread"] as? String,
                      let chat = account.sessions.first(where: { $0.id == thread }),
                      op != "watch" || chat.sourceProfile == nil else { return nil }
            }
            body["profile"] = owner
        }
        return body
    }

    func updateProfiles(_ profiles: [Profile], added: String? = nil) {
        self.profiles = profiles
        if let added { selected = added }
        if let selected, !profiles.contains(where: { $0.id == selected }) {
            self.selected = nil
            page = "home"
        }
    }

    func send(_ op: String = "status", _ values: [String: Any] = [:], profile: String? = nil) {
        guard !busy, !demo else { return }
        guard let body = command(op, values, profile: profile) else { return }
        busy = true
        timer?.invalidate()
        error = ""
        let data = try! JSONSerialization.data(withJSONObject: body)
        let root = Bundle.main.resourceURL!
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            let task = Process(), input = Pipe(), output = Pipe()
            task.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
            task.arguments = ["-I", "-B", root.appendingPathComponent("bridge.py").path]
            task.currentDirectoryURL = root
            task.standardInput = input
            task.standardOutput = output
            task.standardError = FileHandle.nullDevice
            let response: Response
            do {
                try task.run()
                input.fileHandleForWriting.write(data)
                input.fileHandleForWriting.closeFile()
                let bytes = output.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                response = try JSONDecoder().decode(Response.self, from: bytes)
            } catch {
                response = Response(error: "operation-failed")
            }
            DispatchQueue.main.async { [self] in
                self.busy = false
                self.error = self.message(response.error)
                if let profiles = response.profiles {
                    // A background poll must not undo a tab switch made while it ran.
                    self.updateProfiles(profiles, added: op == "add" ? response.selected : nil)
                }
                self.didUpdate?()
                let interval = self.profiles.contains { $0.enabled && !$0.watched.isEmpty } ? 15.0 : 90.0
                self.timer = Timer.scheduledTimer(withTimeInterval: interval, repeats: false) { [weak self] _ in self?.send("poll") }
            }
        }
    }
}

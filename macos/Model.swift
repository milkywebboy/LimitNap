import SwiftUI
import ServiceManagement

func tr(_ en: String, _ ja: String) -> String {
    if CommandLine.arguments.contains("--ja") { return ja }
    if CommandLine.arguments.contains("--en") { return en }
    let lang = UserDefaults.standard.string(forKey: "uiLanguage") ?? Locale.preferredLanguages.first ?? "en"
    return lang.hasPrefix("ja") ? ja : en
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
    var running: Bool { status == "active" }
    var detail: String {
        switch reason {
        case "verify": return tr("Check the result in Codex", "実行結果を要確認")
        case "goal-paused": return tr("Check Goal in Codex", "Goal の状態を確認")
        case "pending-input": return tr("Waiting for input", "入力・承認待ち")
        case "resumed": return tr("Resumed", "再開しました")
        case "private-turn": return tr("Outside shared server", "共有サーバー外で実行中")
        case "ready-interrupt": return tr("Would pause", "停止条件に該当")
        case "ready-resume": return tr("Ready to resume", "再開可能")
        case "read-only": return tr("Shared server required", "共有接続が必要")
        case "limit-reached", "waiting-reset", "cooldown": return tr("Waiting for reset", "リセット待ち")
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

struct Profile: Identifiable, Decodable {
    var id, label: String
    var enabled: Bool
    var threshold: Int
    var live: Bool
    var windows: [WindowUsage]
    var sessions: [Chat]
    var email: String?
    var workspace: String?
    var error: String?
    var checked: Double?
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

func dateText(_ timestamp: Double?, short: Bool = false) -> String {
    guard let timestamp else { return "—" }
    let df = DateFormatter()
    df.dateFormat = short ? "HH:mm" : "M/d HH:mm"
    return df.string(from: Date(timeIntervalSince1970: timestamp))
}

let accent = Color(red: 0.44, green: 0.36, blue: 0.91)
let green = Color(red: 0.12, green: 0.67, blue: 0.53)
let amber = Color(red: 0.93, green: 0.56, blue: 0.17)

final class PanelModel: ObservableObject {
    @Published var profiles = [Profile]()
    @Published var busy = false
    @Published var error = ""
    @Published var selected = "default"
    @Published var page = "home"
    @Published var language = UserDefaults.standard.string(forKey: "uiLanguage") ?? ""
    @Published var login = SMAppService.mainApp.status == .enabled
    var didUpdate: (() -> Void)?
    let demo: Bool
    private var timer: Timer?
    var current: Profile? { profiles.first { $0.id == selected } ?? profiles.first }
    var count: Int { profiles.flatMap(\.watched).filter(\.pending).count }
    var total: Int { profiles.flatMap(\.watched).count }

    init(demo: Bool) {
        self.demo = demo
        if demo {
            let t = 1782864000.0
            profiles = [
                Profile(id: "default", label: "Studio", enabled: true, threshold: 95, live: true,
                        windows: [WindowUsage(usedPercent: 96, windowDurationMins: 10080, resetsAt: t + 28800)],
                        sessions: [
                            Chat(id: "app", name: tr("Polish the settings panel", "設定画面の仕上げ"), status: "idle", watched: true, pending: true, reason: "waiting-reset", eta: t + 28800),
                            Chat(id: "api", name: tr("Add API integration tests", "API結合テストの追加"), status: "idle", watched: true, pending: true, reason: "limit-reached", eta: t + 28800),
                            Chat(id: "test", name: tr("Review the migration", "マイグレーションのレビュー"), status: "idle", watched: true, pending: false)
                        ], email: "studio@example.com", checked: t),
                Profile(id: "other", label: "Personal", enabled: true, threshold: 95, live: true,
                        windows: [WindowUsage(usedPercent: 41, windowDurationMins: 300, resetsAt: t+5000)],
                        sessions: [Chat(id: "cli", name: tr("Build the CLI", "CLI の実装"), status: "active", watched: true, pending: false)], checked: t)
            ]
        }
    }

    func message(_ text: String?) -> String {
        switch text {
        case "sign-in": return tr("Open this profile in Codex and sign in.", "このプロファイルを開いてログインしてください。")
        case "busy": return tr("Another check is in progress.", "別の処理が実行中です。")
        case "identity-mismatch": return tr("Account changed. Monitoring blocked.", "アカウント変更を検出。監視を保留中です。")
        case "invalid-home": return tr("Choose a different Codex home.", "別の Codex ホームを指定してください。")
        case "no-account": return tr("Can't verify this account.", "アカウントを確認できません。")
        case "operation-failed": return tr("Operation failed. Check your Codex installation.", "操作に失敗しました。Codex の環境を確認してください。")
        default: return text ?? ""
        }
    }

    func setLanguage(_ lang: String) {
        UserDefaults.standard.set(lang, forKey: "uiLanguage")
        language = lang
    }

    func loginToggle() {
        do {
            if login { try SMAppService.mainApp.unregister() }
            else { try SMAppService.mainApp.register() }
            login = SMAppService.mainApp.status == .enabled
            if SMAppService.mainApp.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
        } catch { self.error = error.localizedDescription }
    }

    func send(_ op: String = "status", _ values: [String: Any] = [:], profile: String? = nil) {
        guard !busy, !demo else { return }
        busy = true
        timer?.invalidate()
        error = ""
        var body = values
        body["op"] = op
        body["profile"] = profile ?? selected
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
                    self.profiles = profiles
                    if let key = response.selected { self.selected = key }
                    if !profiles.contains(where: { $0.id == self.selected }) { self.selected = "default" }
                }
                self.didUpdate?()
                let interval = self.profiles.contains { $0.enabled && !$0.watched.isEmpty } ? 15.0 : 90.0
                self.timer = Timer.scheduledTimer(withTimeInterval: interval, repeats: false) { [weak self] _ in self?.send("poll") }
            }
        }
    }
}

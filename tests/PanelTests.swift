import AppKit
import Foundation

@MainActor private final class TestActions: NSObject, StatusMenuActions {
    var actions: [String] = []
    func openSettings(_ sender: NSMenuItem) { actions.append("settings") }
    func checkForUpdates(_ sender: NSMenuItem) { actions.append("updates") }
}

@main
struct PanelTests {
    @MainActor static func main() {
        // Never change the installed app's preferences or access a live account.
        let suite = "LimitNapTests." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        precondition(AppLanguage.preference(defaults) == .english)
        defaults.set("ja", forKey: AppLanguage.key)
        precondition(AppLanguage.preference(defaults) == .japanese)
        defaults.set("en", forKey: AppLanguage.key)
        precondition(AppLanguage.preference(defaults) == .english)
        defaults.set("", forKey: AppLanguage.key)
        precondition(AppLanguage.preference(defaults) == .system)
        defaults.set("unknown", forKey: AppLanguage.key)
        precondition(AppLanguage.preference(defaults) == .english)
        print("PASS English default and saved language")

        let model = PanelModel(demo: true)
        let first = model.profiles[0]
        var second = model.profiles[1]
        precondition(second.isClaude && !first.isClaude)
        precondition(model.command("launch", [:], profile: second.id) == nil)
        precondition(model.command("prompt", ["thread": "app"], profile: second.id) == nil)
        precondition(model.command("settings", ["enabled": true], profile: second.id) == nil)
        precondition(model.command("settings", ["label": "New"], profile: second.id) != nil)
        second.provider = "codex"
        second.sessions = [Chat(id: "cli", name: "CLI", status: "active", watched: true, pending: false)]
        var sameID = first.sessions[0]
        sameID.eta = 100
        second.sessions.append(sameID)
        var waiting = first.sessions[1]
        waiting.eta = nil
        second.sessions.append(waiting)
        second.sessions.append(Chat(id: "ignored", name: "Unwatched", status: "idle", watched: false, pending: false))
        model.updateProfiles([first, second])
        let rows = WatchedSession.ordered(model.profiles)
        precondition(model.selected == nil && model.current == nil)
        precondition(rows.count == 6 && Set(rows.map(\.id)).count == 6)
        precondition(model.count == 4 && rows[0].profile.id == second.id)
        precondition(rows[3].chat.pending && rows[3].chat.eta == nil && !rows[4].chat.pending)
        precondition(model.command("settings", ["enabled": true], profile: nil) == nil)
        precondition(model.command("stop", [:], profile: "unknown") == nil)
        for op in ["unwatch", "stop", "prompt"] {
            let body = model.command(op, ["thread": sameID.id], profile: second.id)
            precondition(body?["profile"] as? String == second.id && body?["thread"] as? String == sameID.id)
        }
        model.selected = second.id
        precondition(model.command("poll", [:], profile: nil)?["profile"] == nil)
        model.updateProfiles([first, second])
        precondition(model.current?.id == second.id)
        model.updateProfiles([first])
        precondition(model.selected == nil)
        model.updateProfiles([first, second], added: second.id)
        precondition(model.current?.id == second.id)
        print("PASS ALL ordering, account routing, duplicate thread IDs and tab selection")

        precondition(!StatusMenu.isSecondary(.leftMouseUp, modifiers: []))
        precondition(!StatusMenu.isSecondary(.leftMouseUp, modifiers: [.shift]))
        precondition(StatusMenu.isSecondary(.rightMouseUp, modifiers: []))
        precondition(StatusMenu.isSecondary(.leftMouseUp, modifiers: [.control]))
        _ = NSApplication.shared
        let target = TestActions()
        for (language, titles) in [
            (AppLanguage.english, ["Open Settings", "Check for Updates", "Quit"]),
            (.japanese, ["設定を開く", "アップデートを確認", "終了"])
        ] {
            AppLanguage.current = language
            let menu = StatusMenu.make(target: target)
            precondition(menu.items.map(\.title) == titles)
            precondition(menu.items[2].action == #selector(NSApplication.terminate(_:)))
            precondition(menu.items[2].target === NSApplication.shared)
            target.actions = []
            menu.performActionForItem(at: 0)
            menu.performActionForItem(at: 1)
            precondition(target.actions == ["settings", "updates"])
        }
        model.openSettings()
        precondition(model.page == "settings" && model.settingsLabel == second.label)
        model.openSettings(account: first)
        precondition(model.selected == first.id && model.settingsLabel == first.label)
        model.selected = nil
        model.page = "home"
        model.openSettings()
        precondition(model.page == "settings" && model.current == nil && model.settingsLabel.isEmpty)
        print("PASS primary and secondary clicks, localized menu order, actions and settings")
        runUpdateTests()
    }
}

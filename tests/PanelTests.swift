import AppKit
import Foundation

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
        for (language, title) in [(AppLanguage.english, "Quit LimitNap"), (.japanese, "LimitNap を終了")] {
            AppLanguage.current = language
            let menu = StatusMenu.make()
            precondition(menu.items.count == 1 && menu.items[0].title == title)
            precondition(menu.items[0].action == #selector(NSApplication.terminate(_:)))
            precondition(menu.items[0].target === NSApplication.shared)
        }
        print("PASS primary and secondary clicks and localized Quit action")
    }
}

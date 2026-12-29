import AppKit
import Foundation

@MainActor private final class TestActions: NSObject, StatusMenuActions {
    var actions: [String] = []
    func openSettings(_ sender: NSMenuItem) { actions.append("settings") }
    func checkForUpdates(_ sender: NSMenuItem) { actions.append("updates") }
}

@main
struct PanelTests {
    @MainActor static func testWatchPicker() {
        let model = PanelModel(demo: true)
        var first = model.profiles[0]
        let claude = model.profiles[1]
        var second = first
        second.id = "another"
        second.label = "Work"
        first.sessions = [Chat(id: "shared", name: "First task", status: "idle", watched: true, pending: false)]
        second.sessions = [Chat(id: "shared", name: "Second task", status: "idle", watched: false, pending: false)]
        model.updateProfiles([first, claude, second])
        func groups(_ search: String = "") -> [WatchPicker.Group] {
            WatchPicker.groups(model.profiles, selected: model.selected, search: search)
        }
        precondition(groups().map(\.id) == [first.id, second.id])
        precondition(groups(" task ").flatMap(\.sessions).map(\.watched) == [true, false])
        precondition(groups(" woRK ").map(\.id) == [second.id])
        precondition(groups("absent").isEmpty)
        let matches = groups("SECOND")
        precondition(matches.count == 1 && matches[0].id == second.id)
        let body = model.command("watch", ["thread": matches[0].sessions[0].id], profile: matches[0].id)
        precondition(body?["thread"] as? String == "shared" && body?["profile"] as? String == second.id)
        precondition(model.command("watch", ["thread": "shared"], profile: nil) == nil)
        model.updateProfiles([first, claude, second])
        precondition(model.selected == nil)
        model.selected = first.id
        precondition(groups().map(\.id) == [first.id] && groups("second").isEmpty)
        model.selected = claude.id
        precondition(groups().isEmpty)
        print("PASS ALL picker, search, account isolation and watch routing")
    }

    @MainActor static func testOtherHistory() {
        let fixture = """
        [
            {"id":"first","label":"Studio","enabled":false,"threshold":95,"live":true,"windows":[],
             "sessions":[],"history":[{"id":"past","name":"Older project","updatedAt":1782864000,
                                       "sourceProfile":"second","sourceLabel":"Lab"}]},
            {"id":"second","label":"Lab","enabled":false,"threshold":95,"live":true,"windows":[],
             "sessions":[{"id":"past","name":"Local project","watched":false,"pending":false,"status":"idle"}]}
        ]
        """
        let profiles = try! JSONDecoder().decode([Profile].self, from: Data(fixture.utf8))
        precondition(profiles[0].history?.first?.updatedAt == 1782864000 && profiles[1].history == nil)
        let all = WatchPicker.groups(profiles, selected: nil, search: " PROJECT ")
        precondition(all.count == 2 && all[0].sessions.isEmpty && all[1].history.isEmpty)
        precondition(all[0].history.first?.id == "past" && all[1].sessions.count == 1)
        for query in ["studio", "Older"] {
            let found = WatchPicker.groups(profiles, selected: nil, search: query)
            precondition(found.count == 1 && found[0].history.first?.id == "past")
        }
        precondition(WatchPicker.groups(profiles, selected: "second", search: "Older").isEmpty)
        precondition(WatchPicker.groups(profiles, selected: "first", search: "")[0].history.count == 1)
        precondition(WatchedSession.ordered(profiles).isEmpty)
        let model = PanelModel(demo: true)
        model.updateProfiles(profiles)
        for op in ["watch", "unwatch", "prompt", "reviewed", "stop"] {
            precondition(model.command(op, ["thread": "past"], profile: "first") == nil)
        }
        precondition(model.command("watch", ["thread": "past"], profile: "second") != nil)
        let request = ["thread": "past", "sourceProfile": "second"]
        let body = model.command("watch-history", request, profile: "first")
        precondition(body?["profile"] as? String == "first" && body?["sourceProfile"] as? String == "second")
        precondition(body?["thread"] as? String == "past" && model.selected == nil)
        precondition(model.command("watch-history", request, profile: "second") == nil)
        precondition(model.command("watch-history", ["thread": "past"], profile: "first") == nil)
        precondition(model.command("watch-history", ["thread": "past", "sourceProfile": "first"], profile: "first") == nil)
        precondition(model.command("watch-history", ["thread": "new", "sourceProfile": "second"], profile: "first") == nil)
        model.selected = "first"
        precondition(model.command("watch-history", request, profile: nil)?["profile"] as? String == "first")
        var owner = profiles[0]
        owner.history = []
        var watched = Chat(id: "past", name: "Older project", status: "unknown", watched: true, pending: false,
                           reason: "source-account", sourceProfile: "second", sourceLabel: "Lab")
        let issue = watched.sourceIssue(owner: owner.label)!
        precondition(issue.contains(owner.label) && issue.contains("Lab"))
        for reason in ["source-missing", "source-conflict", "source-offline"] {
            watched.reason = reason
            precondition(watched.sourceIssue(owner: owner.label) != nil)
        }
        watched.reason = "waiting-reset"
        precondition(watched.sourceIssue(owner: owner.label) == nil)
        owner.sessions = [watched]
        model.updateProfiles([owner, profiles[1]])
        model.selected = nil
        precondition(WatchedSession.ordered(model.profiles).first?.profile.id == "first")
        precondition(model.command("watch-history", request, profile: "first") == nil)
        precondition(model.command("watch", ["thread": "past"], profile: "first") == nil)
        for op in ["unwatch", "prompt", "reviewed", "stop"] {
            precondition(model.command(op, ["thread": "past"], profile: "first")?["profile"] as? String == "first")
        }
        print("PASS cross-home watch selection, source verification and owner controls")
    }

    @MainActor static func testReviewBadge() {
        let model = PanelModel(demo: true)
        var account = model.profiles[0]
        let other = model.profiles[1]
        var chat = Chat(id: "work", name: "Task", status: "idle", watched: true, pending: false)
        account.sessions = [account.sessions[0], chat]
        model.updateProfiles([account, other])
        model.selected = other.id
        precondition(!model.hasUnreadReviews && model.count == 1)
        chat.reviewID = "first-failure"
        account.sessions[1] = chat
        model.updateProfiles([account, other])
        precondition(model.hasUnreadReviews && model.count == 1)
        var redraws = 0
        model.didUpdate = { redraws += 1 }
        model.markBadgeSeen()
        model.markBadgeSeen()
        precondition(!model.hasUnreadReviews && redraws == 1 && model.count == 1)
        precondition(model.profiles[0].watched[1].reviewID == chat.reviewID)
        model.updateProfiles([account, other])
        precondition(!model.hasUnreadReviews)
        model.selected = nil
        let body = model.command("reviewed", ["thread": chat.id, "reviewID": chat.reviewID!], profile: account.id)
        precondition(body?["profile"] as? String == account.id && body?["thread"] as? String == chat.id)
        precondition(body?["reviewID"] as? String == chat.reviewID && model.selected == nil)
        account.sessions[1].reviewID = "later-failure"
        model.updateProfiles([account, other])
        precondition(model.hasUnreadReviews)
        account.sessions[1].reviewID = nil
        model.updateProfiles([account, other])
        precondition(!model.hasUnreadReviews && model.count == 1)
        print("PASS badge dismissal, review routing, refresh and subsequent failures")
    }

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
        testWatchPicker()
        testOtherHistory()
        testReviewBadge()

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

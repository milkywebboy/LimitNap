import SwiftUI

struct WatchPicker: View {
    @ObservedObject var model: PanelModel
    @State private var search = ""

    struct Group: Identifiable {
        let account: Profile
        let sessions: [Chat]
        let history: [HistorySession]
        var id: String { account.id }
    }

    static func groups(_ profiles: [Profile], selected: String?, search: String) -> [Group] {
        let query = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return profiles.compactMap { account in
            guard !account.isClaude, selected == nil || selected == account.id else { return nil }
            let match = query.isEmpty || account.label.localizedCaseInsensitiveContains(query)
            let rows = match ? account.sessions : account.sessions.filter {
                $0.name.localizedCaseInsensitiveContains(query)
            }
            let history = (account.history ?? []).filter {
                match || $0.name.localizedCaseInsensitiveContains(query)
            }
            guard match || !rows.isEmpty || !history.isEmpty else { return nil }
            return Group(account: account, sessions: rows, history: history)
        }
    }

    var body: some View {
        let groups = Self.groups(model.profiles, selected: model.selected, search: search)
        return VStack(alignment: .leading, spacing: 10) {
            TextField(tr("Search accounts or sessions", "アカウント名・会話名で検索"), text: $search)
                .textFieldStyle(.roundedBorder)
            Text(tr("Auto can pause and resume selected sessions. Deselecting cancels any pending resume.",
                    "自動制御がオンのとき、選択した会話を停止・再開します。選択を外すと再開予約も解除されます。"))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            if groups.isEmpty {
                Text(search.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                     ? tr("No Codex accounts available.", "利用できる Codex アカウントがありません。")
                     : tr("No matching accounts or sessions.", "該当するアカウントや会話がありません。"))
                    .foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
                        ForEach(groups) { group in
                            Section {
                                if let error = group.account.error {
                                    Text(model.message(error)).font(.caption).foregroundColor(.orange)
                                        .fixedSize(horizontal: false, vertical: true).padding(.vertical, 6)
                                } else if group.sessions.isEmpty && group.history.isEmpty {
                                    Text(tr("No recent sessions.", "最近の会話がありません。"))
                                        .font(.callout).foregroundStyle(.secondary).padding(.vertical, 8)
                                }
                                ForEach(group.sessions) { chat in
                                    session(chat, in: group.account)
                                        .id(WatchedSession.ID(profile: group.id, thread: chat.id))
                                    Divider()
                                }
                                if !group.history.isEmpty {
                                    HistorySection(model: model, account: group.account, entries: group.history)
                                }
                            } header: {
                                accountHeader(group.account)
                            }
                        }
                    }
                }.frame(maxHeight: .infinity)
            }
            HStack {
                Text(tr("Up to 60 recent chats per account", "アカウントごとに最近の会話を最大60件表示"))
                    .font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button(tr("Done", "完了")) { model.page = "home" }.buttonStyle(.borderedProminent)
            }
        }.padding(18)
    }

    private func accountHeader(_ account: Profile) -> some View {
        let count = account.watched.count
        return HStack(spacing: 7) {
            ProviderLogo(provider: "codex")
            Text(account.label).font(.headline).lineLimit(1)
            if account.display != account.label {
                Text(account.display).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 0)
            Text("\(count) / 30").monospacedDigit().font(.caption.weight(.medium))
                .foregroundColor(count >= 30 ? amber : accent).fixedSize()
        }.padding(.vertical, 8).background(Color(nsColor: .windowBackgroundColor))
    }

    private func session(_ chat: Chat, in account: Profile) -> some View {
        let canAdd = account.error == nil && account.watched.count < 30
        return Button {
            model.send(chat.watched ? "unwatch" : "watch", ["thread": chat.id], profile: account.id)
        } label: {
            HStack(spacing: 8) {
                Image(systemName: chat.watched ? "checkmark.circle.fill" : "circle")
                    .foregroundColor(chat.watched ? accent : .secondary)
                VStack(alignment: .leading, spacing: 3) {
                    Text(chat.name).lineLimit(1).truncationMode(.middle)
                    if let source = chat.sourceLabel {
                        Text(chat.sourceIssue(owner: account.label) ?? tr("Stored in \(source)", "保存元 \(source)"))
                            .font(.caption).foregroundStyle(.secondary).lineLimit(2)
                    }
                }
                Spacer(minLength: 0)
                if chat.running {
                    Text(tr("Running", "実行中")).foregroundColor(green).font(.caption.bold())
                } else if chat.pending {
                    Text(tr("Pending", "再開待ち")).foregroundColor(accent).font(.caption.bold())
                }
            }.padding(.vertical, 9).contentShape(Rectangle())
        }.buttonStyle(.plain)
            .disabled(model.busy || model.demo || (!chat.watched && !canAdd))
            .accessibilityLabel(account.label + " · " + chat.name)
            .accessibilityAddTraits(chat.watched ? .isSelected : [])
            .help(account.label + " · " + chat.name)
    }
}

struct HistorySection: View {
    @ObservedObject var model: PanelModel
    let account: Profile
    let entries: [HistorySession]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Label(tr("Other local history", "別の保存先の履歴"), systemImage: "clock.arrow.circlepath")
                .font(.subheadline.weight(.semibold))
            Text(tr("Add a watch with +. Auto waits until the original shared window uses the same account and workspace as \(account.label).",
                    "＋で監視に追加できます。保存元の共有画面で \(account.label) と同じアカウント・ワークスペースにログインすると、自動制御が可能になります。"))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                .padding(.top, 5).padding(.bottom, 4)
            ForEach(entries) { entry in
                HStack(spacing: 8) {
                    Button {
                        model.send("watch-history", ["thread": entry.id, "sourceProfile": entry.sourceProfile],
                                   profile: account.id)
                    } label: {
                        HStack(spacing: 8) {
                            Image(systemName: "plus.circle").foregroundColor(accent)
                            VStack(alignment: .leading, spacing: 3) {
                                Text(entry.name).lineLimit(1).truncationMode(.middle)
                                Text(tr("Stored in \(entry.sourceLabel)", "保存元 \(entry.sourceLabel)"))
                                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                            Spacer(minLength: 0)
                            Text(dateText(entry.updatedAt)).font(.caption).monospacedDigit()
                                .foregroundStyle(.secondary).fixedSize()
                        }.contentShape(Rectangle())
                    }.buttonStyle(.plain)
                        .disabled(model.busy || model.demo || account.error != nil || account.watched.count >= 30)
                        .accessibilityLabel(tr("Add to Watched", "監視に追加") + " · " + account.label + " · " + entry.name)
                        .help(tr("Add to Watched", "監視に追加") + " · " + entry.name)
                    Button {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(entry.id, forType: .string)
                    } label: {
                        Image(systemName: "doc.on.doc").frame(width: 22, height: 24)
                    }.buttonStyle(.plain).foregroundColor(accent)
                        .accessibilityLabel(tr("Copy session ID", "セッションIDをコピー") + " · " + entry.name)
                        .help(tr("Copy session ID", "セッションIDをコピー"))
                }.padding(.vertical, 5)
                Divider()
            }
        }.padding(.vertical, 8)
    }
}

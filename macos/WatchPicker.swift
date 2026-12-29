import SwiftUI

struct WatchPicker: View {
    @ObservedObject var model: PanelModel
    @State private var search = ""

    struct Group: Identifiable {
        let account: Profile
        let sessions: [Chat]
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
            return match || !rows.isEmpty ? Group(account: account, sessions: rows) : nil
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
                                } else if group.sessions.isEmpty {
                                    Text(tr("No recent sessions.", "最近の会話がありません。"))
                                        .font(.callout).foregroundStyle(.secondary).padding(.vertical, 8)
                                }
                                ForEach(group.sessions) { chat in
                                    session(chat, in: group.account)
                                        .id(WatchedSession.ID(profile: group.id, thread: chat.id))
                                    Divider()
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
                Text(chat.name).lineLimit(1).truncationMode(.middle)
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

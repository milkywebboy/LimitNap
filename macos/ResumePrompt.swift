import SwiftUI

struct ResumePromptEditor: View {
    @ObservedObject var model: PanelModel
    let item: WatchedSession
    @State private var text: String
    @State private var repeatPrompt: Bool
    @State private var saving = false

    init(model: PanelModel, item: WatchedSession) {
        self.model = model
        self.item = item
        _text = State(initialValue: item.chat.resumePrompt ?? "")
        _repeatPrompt = State(initialValue: item.chat.repeatPrompt ?? false)
    }

    private var blank: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    private var tooLong: Bool { text.unicodeScalars.count > 4000 }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 7) {
                ProviderLogo(provider: "codex")
                Text(item.profile.label).foregroundColor(accent)
                Text(item.chat.name).lineLimit(1).truncationMode(.middle)
            }.font(.headline)
            Text(tr("Add instructions to the next automatic continuation in this conversation. Saving does not send a message now.",
                    "この会話の次回の自動再開時に、続行指示と一緒に送ります。保存した時点では送信しません。"))
                .font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            TextEditor(text: $text)
                .font(.body).scrollContentBackground(.hidden).padding(8)
                .background(Color(nsColor: .textBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
                .overlay(RoundedRectangle(cornerRadius: 10).stroke(Color.secondary.opacity(0.22)))
                .accessibilityLabel(Text(tr("Additional instructions", "再開時の追加指示")))
            HStack {
                Toggle(tr("Use on every resume", "毎回の再開時に送信"), isOn: $repeatPrompt)
                    .toggleStyle(.checkbox).disabled(blank)
                Spacer()
                Text(String(text.unicodeScalars.count) + " / 4,000").monospacedDigit().font(.caption)
                    .foregroundColor(tooLong ? .red : .secondary)
            }
            Text(tr("Saved locally as plain text. Avoid secrets. Leave blank for the standard continuation.",
                    "この Mac に平文で保存します。秘密情報は入力しないでください。空欄なら標準の続行指示だけを送ります。"))
                .font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            HStack {
                if item.chat.resumePrompt != nil {
                    Button(tr("Clear", "クリア")) { text = ""; repeatPrompt = false }
                }
                Spacer()
                Button(tr("Cancel", "キャンセル")) { model.page = "home" }
                Button(tr("Save", "保存")) {
                    saving = true
                    model.send("prompt", ["thread": item.chat.id, "text": text, "repeat": !blank && repeatPrompt],
                               profile: item.profile.id)
                }
                .buttonStyle(.borderedProminent).disabled(tooLong || model.busy || model.demo)
            }
        }
        .disabled(saving)
        .padding(20)
        .onChange(of: model.busy) { busy in
            guard saving && !busy else { return }
            saving = false
            if model.error.isEmpty { model.page = "home" }
        }
    }
}

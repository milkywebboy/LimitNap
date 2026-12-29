import AppKit

/// Only the public release list is requested. Never download or install a build.
@MainActor final class UpdateCheck {
    private var checking = false
    private static let releases = URL(string: "https://github.com/milkywebboy/LimitNap/releases")!

    struct Version: Comparable {
        let tag: String
        private let parts: [Int]

        init?(_ tag: String) {
            let raw = tag.hasPrefix("v") ? String(tag.dropFirst()) : tag
            let pieces = raw.split(separator: ".", omittingEmptySubsequences: false)
            let parts = pieces.compactMap { Int($0) }
            guard pieces.count == 3, parts.count == 3, parts.allSatisfy({ $0 >= 0 }),
                  parts.map(String.init).joined(separator: ".") == raw else { return nil }
            self.tag = tag
            self.parts = parts
        }

        static func == (lhs: Self, rhs: Self) -> Bool { lhs.parts == rhs.parts }
        static func < (lhs: Self, rhs: Self) -> Bool { lhs.parts.lexicographicallyPrecedes(rhs.parts) }
    }

    static func latest(in data: Data) throws -> Version {
        // GitHub's /latest endpoint omits prereleases, including our experimental builds.
        struct Release: Decodable { let tag_name: String; let draft: Bool }
        let releases = try JSONDecoder().decode([Release].self, from: data)
        guard let version = releases.compactMap({ $0.draft ? nil : Version($0.tag_name) }).max()
        else { throw URLError(.cannotParseResponse) }
        return version
    }

    static func fetch() async throws -> Version {
        let config = URLSessionConfiguration.ephemeral
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.timeoutIntervalForRequest = 10
        config.timeoutIntervalForResource = 15
        let session = URLSession(configuration: config)
        defer { session.finishTasksAndInvalidate() }
        let url = URL(string: "https://api.github.com/repos/milkywebboy/LimitNap/releases?per_page=100")!
        var request = URLRequest(url: url)
        request.setValue("LimitNap", forHTTPHeaderField: "User-Agent")
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        let (data, response) = try await session.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200,
              response.url?.host == url.host, response.url?.scheme == "https" else {
            throw URLError(.badServerResponse)
        }
        return try latest(in: data)
    }

    func check() {
        guard !checking else { return }
        checking = true
        Task {
            defer { checking = false }
            let installed = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String
            let latest = try? await Self.fetch()
            show(installed: installed.flatMap(Version.init), latest: latest)
        }
    }

    private func show(installed: Version?, latest: Version?) {
        let alert = NSAlert()
        var destination: URL?
        if let installed, let latest {
            if latest > installed {
                alert.messageText = tr("LimitNap \(latest.tag) is available", "LimitNap \(latest.tag) が利用できます")
                alert.informativeText = tr("You’re running LimitNap \(installed.tag). See GitHub for build instructions.",
                                           "現在のバージョンは \(installed.tag) です。更新手順は GitHub をご覧ください。")
                // Construct the link from validated numeric components, never a server-provided URL.
                destination = Self.releases.appendingPathComponent("tag").appendingPathComponent(latest.tag)
                alert.addButton(withTitle: tr("Open Release", "リリースを開く"))
            } else {
                alert.messageText = tr("LimitNap is up to date", "LimitNap は最新です")
                alert.informativeText = tr("You’re running LimitNap \(installed.tag)", "現在のバージョンは \(installed.tag) です。")
            }
        } else {
            alert.alertStyle = .warning
            alert.messageText = tr("Couldn’t check for updates", "アップデートを確認できませんでした")
            alert.informativeText = tr("Try again later or check the releases on GitHub.",
                                       "後でもう一度試すか、GitHub のリリースをご確認ください。")
            destination = Self.releases
            alert.addButton(withTitle: tr("View Releases", "リリース一覧を開く"))
        }
        alert.addButton(withTitle: destination == nil ? "OK" : tr("Cancel", "キャンセル"))
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn, let destination {
            NSWorkspace.shared.open(destination)
        }
    }
}

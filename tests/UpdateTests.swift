import Foundation

@MainActor func runUpdateTests() {
    typealias Version = UpdateCheck.Version
    precondition(Version("v0.10.0")! > Version("0.9.9")!)
    precondition(Version("0.4.0")! == Version("v0.4.0")!)
    precondition(Version("v1.0.0")! > Version("v0.11.2")!)
    precondition(Version("v0.4.1")! > Version("v0.4.0")!)
    for invalid in ["", "v0.3", "-1.0.2", "v01.2.3", "v1.2.3/extra", "v1.2.3?redirect", "1..3"] {
        precondition(Version(invalid) == nil)
    }
    let list = Data("""
    [
      {"tag_name":"v9.0.0","draft":true},
      {"tag_name":"v0.10.0","draft":false,"prerelease":true},
      {"tag_name":"v0.9.9","draft":false,"prerelease":false},
      {"tag_name":"bad-tag","draft":false}
    ]
    """.utf8)
    precondition((try? UpdateCheck.latest(in: list))?.tag == "v0.10.0")
    for bad in ["[]", "{}", "[{\"tag_name\":\"v2.0.0\",\"draft\":true}]"] {
        precondition((try? UpdateCheck.latest(in: Data(bad.utf8))) == nil)
    }
    print("PASS numeric update ordering, prereleases, drafts and invalid responses")
}

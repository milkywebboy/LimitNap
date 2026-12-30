cask "limitnap" do
  version "0.6.0"
  sha256 "c098815a2de15d191c100d756559c97ff7bb20eda53ea55c571b46936f2d5887"

  url "https://github.com/milkywebboy/LimitNap/releases/download/v#{version}/LimitNap-#{version}.dmg"
  name "LimitNap"
  desc "Pause selected Codex sessions near usage limits and resume after a reset"
  homepage "https://github.com/milkywebboy/LimitNap"

  depends_on macos: :ventura

  app "LimitNap.app"

  caveats <<~EOS
    LimitNap is experimental, ad hoc signed and not notarized by Apple.
    macOS may block the downloaded app. Building from source is also supported.
    The local helper requires /usr/bin/python3 (3.9+) from Xcode Command Line Tools.
    For Codex monitoring, use a current ChatGPT desktop app in /Applications.
    Auto is off by default. Delayed usage data can still result in credit use.
  EOS
end

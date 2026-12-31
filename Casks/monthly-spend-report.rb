cask "monthly-spend-report" do
  version "0.1.0"
  sha256 "77a5355bd5e72448443284a8954335ba936d829767d8d048b5cfe56ea6be8de0"

  url "https://github.com/Yatin03/monthly-spend-report/releases/download/v#{version}/Monthly-Spend-Report.zip"
  name "Monthly Spend Report"
  desc "Shows where your money goes from your bank and credit card statements"
  homepage "https://github.com/Yatin03/monthly-spend-report"

  depends_on arch: :arm64
  depends_on macos: :ventura

  app "Monthly Spend Report.app"

  caveats <<~EOS
    This app is not signed with an Apple developer account, so macOS blocks it the
    first time. Try to open it once, then choose Open Anyway in
    System Settings > Privacy & Security.

    Uninstalling keeps your saved data. To remove it, choose Delete all data in the
    app's Settings first.
  EOS
end

# lapbot for Windows, in one line:
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/adityabrabb/lapbot/main/install.ps1 | iex"
#
# It gets uv (https://docs.astral.sh/uv), which brings a Python of its own, then
# lapbot, and then starts the setup. It needs no administrator. Running it again
# updates lapbot and keeps the bot.

# In a block, so that nothing runs when only half of this file arrives, and
# nothing stays behind in the window.
& {
    $lapbotSource = "https://github.com/adityabrabb/lapbot/archive/refs/heads/main.zip"
    if ($env:LAPBOT_SOURCE) { $lapbotSource = $env:LAPBOT_SOURCE }

    function Find-Uv {
        $found = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($found) { return $found.Source }
        $usual = Join-Path $HOME ".local\bin\uv.exe"
        if (Test-Path $usual) { return $usual }
    }

    $uv = Find-Uv
    if (-not $uv) {
        Write-Host "`nGetting uv, which brings Python along..."
        powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
        $uv = Find-Uv
        if (-not $uv) {
            Write-Host "`nuv did not install. See https://docs.astral.sh/uv" -ForegroundColor Red
            return
        }
    }

    # Windows cannot replace a program while it runs. Whoever had it start at
    # login gets that back afterwards, without being asked again.
    $lapbot = Join-Path (& $uv tool dir --bin) "lapbot.exe"
    $wasOn = (Test-Path $lapbot) -and ((& $lapbot stop) -like "*login*")

    Write-Host "`nGetting lapbot..."
    & $uv tool install --quiet --force --managed-python "lapbot @ $lapbotSource"
    if ($LASTEXITCODE) {
        if ($wasOn) { & $lapbot start }
        Write-Host "`nlapbot did not install. Is this laptop online? Then try again." -ForegroundColor Red
        return
    }
    # So that a new terminal knows the command.
    & $uv tool update-shell --quiet

    if ($wasOn) {
        & $lapbot start
    } elseif ([Console]::IsInputRedirected) {
        Write-Host "`nInstalled. Now run: $lapbot setup"
    } else {
        Write-Host ""
        & $lapbot setup
    }
}

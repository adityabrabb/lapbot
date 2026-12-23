#!/bin/sh
# lapbot for Linux and macOS, in one line:
#
#   curl -LsSf https://raw.githubusercontent.com/adityabrabb/lapbot/main/install.sh | sh
#
# It gets uv (https://docs.astral.sh/uv), which brings a Python of its own, then
# lapbot, and then starts the setup. It never asks for sudo. Running it again
# updates lapbot and keeps the bot.
set -eu

UV_HOME="$HOME/.local/bin"
LAPBOT="https://github.com/adityabrabb/lapbot/archive/refs/heads/main.zip"

say() { printf '\n%s\n' "$*"; }

fail() {
    printf '\n%s\n' "$*" >&2
    exit 1
}

fetch() {
    if command -v curl >/dev/null; then
        curl -LsSf "$1"
    elif command -v wget >/dev/null; then
        wget -qO- "$1"
    else
        fail "This needs curl or wget. Install one of them and try again."
    fi
}

find_uv() {
    command -v uv || {
        if [ -x "$UV_HOME/uv" ]; then echo "$UV_HOME/uv"; fi
    }
}

# In a function, so that nothing runs when only half of this file arrives.
main() {
    uv=$(find_uv)
    if [ -z "$uv" ]; then
        say "Getting uv, which brings Python along..."
        fetch https://astral.sh/uv/install.sh | UV_INSTALL_DIR="$UV_HOME" sh
        uv=$(find_uv)
        [ -n "$uv" ] || fail "uv did not install. See https://docs.astral.sh/uv"
    fi

    # An update must not leave the old copy running. Whoever had it start at
    # login gets that back afterwards, without being asked again.
    lapbot="$("$uv" tool dir --bin)/lapbot"
    was_on=no
    if [ -x "$lapbot" ]; then
        case "$("$lapbot" stop 2>/dev/null)" in *login*) was_on=yes ;; esac
    fi

    say "Getting lapbot..."
    if ! "$uv" tool install --quiet --force --managed-python \
        "lapbot @ ${LAPBOT_SOURCE:-$LAPBOT}"; then
        if [ "$was_on" = yes ]; then "$lapbot" start; fi
        fail "lapbot did not install. Is this laptop online? Then try again."
    fi
    # So that a new terminal knows the command.
    "$uv" tool update-shell --quiet || true

    # This script itself came in through the pipe, so the answers have to be
    # read from the terminal.
    if [ "$was_on" = yes ]; then
        "$lapbot" start
    elif (: </dev/tty) 2>/dev/null; then
        echo
        "$lapbot" setup </dev/tty
    else
        say "Installed. Now run: $lapbot setup"
    fi
}

main

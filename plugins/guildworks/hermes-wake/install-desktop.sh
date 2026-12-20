#!/bin/sh
set -eu
umask 077

if [ "$#" -ne 1 ]; then
    printf '%s\n' 'Usage: sh install-desktop.sh /absolute/path/to/existing/profile-home' >&2
    exit 2
fi
case "$1" in
    /*) ;;
    *) printf '%s\n' 'Use an absolute profile home.' >&2; exit 2 ;;
esac
test -f "$1/config.yaml"
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
target="$1/plugins/guildworks-desktop-wake"
mkdir -p -m 700 -- "$1/plugins"
mkdir -m 700 -- "$target"
install -m 600 -- "$source_dir/desktop_plugin/plugin.yaml" "$target/plugin.yaml"
install -m 600 -- "$source_dir/desktop_plugin/guildworks_wake.py" "$target/guildworks_wake.py"
install -m 600 -- "$source_dir/desktop_plugin/__init__.py" "$target/__init__.py"
printf '%s\n' 'Installed the disabled Guildworks Desktop wake plugin; config and OAuth were not changed.'
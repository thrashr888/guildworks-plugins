#!/bin/sh
set -eu
umask 077
if [ "$#" -ne 1 ] || [ -z "$1" ]; then
    printf '%s\n' 'Usage: sh install.sh /absolute/path/to/new-install-dir' >&2
    exit 2
fi
case "$1" in
    /*) ;;
    *) printf '%s\n' 'Use an absolute install path.' >&2; exit 2 ;;
esac
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
# Never modify an existing install or profile; nothing starts automatically.
mkdir -m 700 -- "$1"
install -m 700 -- "$source_dir/desktop_plugin/guildworks_wake.py" "$1/guildworks-wake.py"
install -m 600 -- "$source_dir/config.example.yaml" "$1/config.example.yaml"
printf '%s\n' 'Installed Guildworks Hermes wake adapter; no gateway, configuration or OAuth changes made.'

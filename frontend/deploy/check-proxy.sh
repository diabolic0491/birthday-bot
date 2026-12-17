#!/bin/sh
set -eu
key=${BIRTHDAI_PROXY_SECRET:-}
if [ -n "$key" ]; then
    case "$key" in *[!0-9a-f]*) exit 1 ;; esac
    [ "${#key}" -eq 64 ] || exit 1
fi

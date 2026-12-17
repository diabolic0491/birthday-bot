#!/bin/sh
set -eu
if [ "$#" -lt 2 ] || [ "$1" != postgres ]; then
    exit 64
fi
shift
exec setpriv --reuid=postgres --regid=postgres --init-groups -- "$@"

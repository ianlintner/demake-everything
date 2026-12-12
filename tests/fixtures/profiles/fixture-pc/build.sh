#!/usr/bin/env bash
set -eu
printf 'fixture build: DMK_PROFILE=%s -> %s\n' "${DMK_PROFILE:-none}" "$2"
: > "$2"

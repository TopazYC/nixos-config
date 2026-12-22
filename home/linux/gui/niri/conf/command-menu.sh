#!/bin/sh
# Niri's Mod+P entry point for the shared desk commands.
set -eu

command_dir=$(dirname "$(readlink -f "$0")")
if ! error=$(nu --no-config-file "$command_dir/command.nu" --palette 2>&1); then
	notify-send '命令执行失败' "$error"
	exit 1
fi

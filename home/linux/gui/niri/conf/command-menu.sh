#!/bin/sh
# Command palette bound to Mod+P in niri (see keybindings.kdl).
#
# Add one line per command inside the heredoc below:
#   alias<TAB>description
# Noctalia shows the text before the tab as the title and the rest as the
# description; typing either part filters the list, and Enter runs the
# matching branch in the case statement at the bottom.
set -u

menu() {
	cat <<'EOF'
kw	结束微信 (pkill -f wechat)
EOF
}

choice=$(menu | noctalia dmenu -p "命令") || exit 0
[ -n "$choice" ] || exit 0

# The alias is the first whitespace-separated field (before the tab).
key=${choice%%[[:space:]]*}

case "$key" in
	kw) pkill -f wechat || true ;;
	*) notify-send "Command palette" "Unknown alias: $key" ;;
esac

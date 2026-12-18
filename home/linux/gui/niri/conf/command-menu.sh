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
rw	重启微信 (restart WeChat)
EOF
}

choice=$(menu | noctalia dmenu -p "命令") || exit 0
[ -n "$choice" ] || exit 0

# The alias is the first whitespace-separated field (before the tab).
key=${choice%%[[:space:]]*}

case "$key" in
	kw) pkill -f wechat || true ;;
	rw)
		pkill -x wechat || true
		remaining=50
		while pgrep -x wechat >/dev/null; do
			if [ "$remaining" -eq 0 ]; then
				notify-send "重启微信失败" "微信未能在 5 秒内退出"
				exit 1
			fi
			sleep 0.1
			remaining=$((remaining - 1))
		done
		exec wechat
		;;
	*) notify-send "Command palette" "Unknown alias: $key" ;;
esac

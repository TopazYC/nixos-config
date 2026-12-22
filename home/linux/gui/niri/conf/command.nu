const command_file = path self

def commands [] {
    [
        {name: 'wechat stop', alias: kw, description: '结束微信', terminal: false, run: {|| wechat-stop (^id -u | str trim) }}
        {name: 'wechat restart', alias: rw, description: '重启微信', terminal: false, run: {|| wechat-restart }}
        {name: 'touchpad check', alias: '', description: '查看触摸板和睡眠唤醒的内核日志', terminal: true, run: {|| touchpad check }}
        {name: 'touchpad restore', alias: '', description: '重新初始化内置触摸板（需要 sudo）', terminal: true, run: {|| touchpad restore }}
    ]
}

def command-rows [entries: list] {
    $entries | each {|entry|
        let description = if $entry.alias == '' {
            $entry.description
        } else {
            $"($entry.description) \(($entry.alias)\)"
        }
        [$entry.name $description] | str join (char tab)
    } | str join (char newline)
}

def wechat-stop [uid: string] {
    let result = ^pkill -u $uid -x wechat | complete
    if $result.exit_code > 1 {
        error make {msg: ($result.stderr | str trim)}
    }
}

def wechat-restart [] {
    let uid = ^id -u | str trim
    wechat-stop $uid
    for attempt in 0..50 {
        let result = ^pgrep -u $uid -x wechat | complete
        if $result.exit_code == 1 {
            ^niri msg action spawn -- wechat
            return
        }
        if $result.exit_code != 0 {
            error make {msg: ($result.stderr | str trim)}
        }
        if $attempt < 50 {
            sleep 100ms
        }
    }
    error make {msg: '重启微信失败：微信未能在 5 秒内退出'}
}

# Show recent kernel messages about the Fisher touchpad and system sleep.
export def "touchpad check" [] {
    ^journalctl -k -b --no-pager -g 'CUST0001|PM: suspend' -n 20
}

# Reinitialize only the Fisher touchpad after an I²C resume failure.
export def "touchpad restore" [] {
    ^sudo /run/current-system/sw/bin/bash -eu -c '
        device=i2c-CUST0001:00
        driver=/sys/bus/i2c/drivers/i2c_hid_acpi
        node=/sys/bus/i2c/devices/$device

        if [[ ! -e "$node" || ! -w "$driver/bind" || ! -w "$driver/unbind" ]]; then
            echo "Fisher touchpad or i2c_hid_acpi driver is unavailable." >&2
            exit 1
        fi

        if [[ -L "$driver/$device" ]]; then
            printf "%s\n" "$device" > "$driver/unbind"
            sleep 1
        elif [[ -L "$node/driver" ]]; then
            echo "Fisher touchpad is bound to a different driver." >&2
            exit 1
        fi

        if ! printf "%s\n" "$device" > "$driver/bind"; then
            sleep 2
            printf "%s\n" "$device" > "$driver/bind"
        fi
    '
    print 'Touchpad reinitialized. Test pointer movement and clicking.'
}

# Open the desktop command picker, or run a command by name.
# Run `desk list` to list commands and their aliases.
def main [--palette, ...words: string] {
    let entries = commands
    let requested = $words | str join ' '
    if $requested == 'list' {
        print (command-rows $entries)
        return
    }

    let name = if ($words | is-empty) {
        let rows = command-rows $entries
        let result = if $palette {
            $rows | ^noctalia dmenu -p '命令' | complete
        } else {
            $rows | ^fzf --prompt 'desk> ' --delimiter (char tab) --no-multi | complete
        }
        if $result.exit_code in [1 130] {
            return
        }
        if $result.exit_code != 0 {
            error make {msg: ($result.stderr | str trim)}
        }
        $result.stdout | str trim | split row (char tab) | first
    } else {
        $requested
    }
    if $name == '' {
        return
    }

    let matches = $entries | where {|entry| $entry.name == $name or $entry.alias == $name }
    if ($matches | is-empty) {
        error make {msg: $"未知命令：($name)。运行 desk list 查看可用命令。"}
    }
    let entry = $matches | first
    if $palette and $entry.terminal {
        ^foot --hold nu --no-config-file $command_file $entry.name
    } else {
        do $entry.run
    }
}

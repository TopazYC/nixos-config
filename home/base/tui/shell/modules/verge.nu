# Fisher runs Verge in the login session. Coral runs it on the Biri desktop.
def api [path: string, method = GET, body?: record] {
  let socket = $env.CLASH_VERGE_SOCKET? | default {
    let biri = "/run/coral-desktop/clash-verge-rev/verge-mihomo.sock"
    if ($biri | path exists) { $biri } else {
      $"($env.XDG_RUNTIME_DIR)/clash-verge-rev/verge-mihomo.sock"
    }
  }
  let args = if $body == null { [] } else { ["--json" ($body | to json -r)] }
  let reply = (^curl -qfsS --max-time 3 --noproxy '*' --unix-socket $socket
    -X $method ...$args $"http://localhost/($path)" | complete)
  if $reply.exit_code != 0 {
    error make {msg: $"无法访问 Clash Verge 的 ($path)，请检查客户端和订阅。($reply.stderr | str trim)"}
  }
  if $method == "GET" { $reply.stdout | from json }
}

def selector [mode: string] {
  let group = if $mode == "global" { "GLOBAL" } else { '🧱 GFW' }
  api $"proxies/($group | url encode --all)"
}

# Keep the original name for Mihomo. Give IPv6 nodes a distinct, shell-friendly key.
def short-name [name: string] {
  let key = ($name | str replace -r '^[^\p{L}\p{N}\[]+\s+' ''
    | str replace -r '\s+\((free|[\d.]+x)\)$' '')
  $key | str replace -r '^\[v6\](.+)$' '${1}-v6'
}

def choices [group: record] {
  $group.all | enumerate | each {|row|
    {
      index: ($row.index + 1)
      current: (if $row.item == $group.now { '✓' } else { '' })
      key: (short-name $row.item)
      name: $row.item
    }
  }
}

def matching [query: string] {
  where {|row| ($row.key | str contains -i $query) or ($row.name | str contains -i $query) }
}

def actions [] { [on off toggle] }

def target [action: string, current: bool] {
  match $action {
    "on" => true
    "off" => false
    "toggle" => (not $current)
    _ => { error make {msg: "可选操作为 on、off、toggle。"} }
  }
}

# 查看或临时切换 Mihomo 的 TUN。Verge 重载配置可能恢复原值。
export def "clash tun" [action?: string@actions] {
  let current = (api configs).tun.enable
  if $action == null { return $current }
  let desired = target $action $current
  if $desired == $current { return $current }
  api configs PATCH {tun: {enable: $desired}}
  let actual = (api configs).tun.enable
  if $actual != $desired { error make {msg: "TUN 未切换成功，请检查 Verge 的服务模式和内核日志。"} }
  $actual
}

# Verge owns the desktop proxy setting. Its Linux tray rebuilds menu IDs after a click.
const menu = "/org/ayatana/NotificationItem/tray_icon_tray_app_clash_verge_rev_tray/Menu"
const interface = "com.canonical.dbusmenu"

def proxy-item [bus: string] {
  let reply = (^busctl --user --timeout=1s -j call $bus $menu $interface
    GetLayout iias 0 1 3 label toggle-state enabled | complete)
  if $reply.exit_code != 0 { return null }
  for entry in ($reply.stdout | from json | get data.1.2) {
    let props = $entry.data.1
    if $props.label?.data? in ["System Proxy" "系统代理" "系統代理"] and $props.toggle-state?.data? in [0 1] {
      return {
        bus: $bus
        id: $entry.data.0
        active: ($props.toggle-state.data == 1)
        enabled: ($props.enabled?.data? | default true)
      }
    }
  }
  null
}

def find-proxy [] {
  let reply = ^busctl --user --timeout=1s -j list | complete
  if $reply.exit_code == 0 {
    let clients = ($reply.stdout | from json
      | where {|c| ($c.name | str starts-with ":") and ($c.process? | default "") =~ '^\.?clash-verge' })
    for client in $clients {
      let item = proxy-item $client.name
      if $item != null { return $item }
    }
  }
  error make {msg: "当前会话找不到 Clash Verge 的系统代理开关，请检查托盘和 D-Bus 会话。"}
}

# 查看或切换 Clash Verge 的系统代理，独立于 TUN 和分流模式。
export def "clash proxy" [action?: string@actions] {
  let item = find-proxy
  if $action == null { return $item.active }
  let desired = target $action $item.active
  if $desired == $item.active { return $item.active }
  if not $item.enabled { error make {msg: "Verge 的系统代理菜单不可用。"} }
  ^busctl --user --timeout=3s call $item.bus $menu $interface Event isvu $item.id clicked i 0 0
  # Verge 2.5.2 ignores tray clicks within 300 ms of the previous one.
  sleep 350ms
  for _ in 1..30 {
    let updated = proxy-item $item.bus
    # GTK flips the old checkmark before Verge finishes applying the desktop setting.
    if $updated != null and $updated.id != $item.id and $updated.active == $desired {
      return $desired
    }
    sleep 100ms
  }
  error make {msg: "未确认系统代理切换成功，请检查 Verge 托盘。"}
}

# 查看当前模式、TUN、系统代理和所选节点。直连模式下显示预选的规则组。
export def clash [] {
  let config = api configs
  let group = selector $config.mode
  let proxy = try { clash proxy } catch { null }
  {mode: $config.mode, tun: $config.tun.enable, proxy: $proxy, group: $group.name, node: $group.now}
}

# 列出节点，可选关键词过滤。左侧编号在过滤后保持不变。
export def "clash list" [query = ""] {
  choices (selector (api configs).mode) | matching $query
}

def complete-nodes [] {
  try {
    clash list | where key =~ '^[\p{L}\p{N}][\p{L}\p{N}_.-]*$'
      | each {|row| {value: $row.key, description: $row.name} }
  } catch { [] }
}

# 搜索选择节点，或直接给出编号、短名或关键词，如 clash use US-B2。
export def "clash use" [query?: string@complete-nodes] {
  let mode = (api configs).mode
  let group = selector $mode
  let rows = choices $group
  let key = $query | default "" | str trim | str lowercase
  let matches = if $key =~ '^\d+$' {
    $rows | where index == ($key | into int)
  } else {
    let exact = $rows | where {|row| $key in [($row.key | str lowercase) ($row.name | str lowercase)] }
    if ($exact | is-empty) { $rows | matching $key } else { $exact }
  }
  if ($matches | is-empty) {
    error make {msg: $"($group.name) 中找不到「($key)」，请用 clash list 查看可选节点。"}
  }
  let picked = if $key != "" and ($matches | length) == 1 {
    $matches | first
  } else {
    if not (is-terminal --stdin) {
      error make {msg: "请用 clash use 加唯一短名或编号。"}
    }
    $matches | input list -f $"($mode) · ($group.name) · 输入关键词筛选，回车选择，Esc 取消"
  }
  if $picked == null { return }
  let path = $"proxies/($group.name | url encode --all)"
  api $path PUT {name: $picked.name}
  if $mode == "direct" { print -e '当前为直连模式，运行 clash mode rule 启用规则代理。' }
  clash
}

def modes [] { [rule global direct] }

# 交互切换模式，或直接指定 rule（规则）、global（全局）、direct（直连）。
export def "clash mode" [mode?: string@modes] {
  let selected = if $mode == null {
    let current = (api configs).mode
    if not (is-terminal --stdin) { error make {msg: "请指定 rule、global 或 direct。"} }
    let menu = [[mode 说明]; [rule 规则] [global 全局] [direct 直连]]
    let picked = $menu | input list $"当前模式 ($current) · 回车选择，Esc 取消"
    $picked.mode?
  } else {
    $mode | str lowercase
  }
  if $selected == null { return }
  if $selected not-in (modes) { error make {msg: "可选模式为 rule、global、direct。"} }
  api configs PATCH {mode: $selected}
  let actual = (api configs).mode
  if $actual != $selected { error make {msg: $"模式切换未生效，当前为 ($actual)。"} }
  $actual
}

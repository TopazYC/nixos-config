#!/usr/bin/env bash
# Generated from 2026-12-23-coral-fisher-walkthrough.org. Edit the named blocks, then run sync.py --write.
set -euo pipefail
if (( $# > 1 )); then echo '请选择一项检查' >&2; exit 2; fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
case "${1:-help}" in
  help|-h|--help)
    cat <<'MENU'
nu check.nu <名称>  /  bash check.sh <名称>
  version      Fisher Live · 快照中四个版本标记
  live         Fisher Live · 第 1 步，UEFI、安装工具和磁盘清单
  ventoy       Fisher Live · 第 1 步，卷标和 VentoyPart 映射（sudo）
  bundle       Fisher Live · 第 1 步，已挂载到 /run/ventoy 的凭据包
  disks        Fisher Live · 第 3 步，目标分区、类型和挂载点
  boot         Coral · 第 5 步，主机、文件系统和服务状态
  keys         Coral · 第 5 步，权限和四个公钥指纹（sudo）
  network      Coral · 第 6 步，校园网启动时间、当前连接、各网卡 DNS 和外网响应（sudo、联网）
  sshd         Coral · 第 7 步，入站 SSH 配置与地址（sudo）
  build        Fisher · 第 9 步，求值并构建 Fisher 和 Coral（可能联网）
  ssh          Fisher · 第 9 步，检查 SSH 参数并实际连接 Coral
  lock         Coral · 第 9 步，比较提交和工作区的锁文件
  hardware     已安装的 Coral · 第 9 步，只打印格式化后的实机硬件配置，不改仓库
  registered   Coral · 第 9 步，查看私有输入是否有正式密文（可能联网）
  decrypt      Coral · 第 9 步，用本机身份试解密，丢弃明文（sudo、可能联网）
  signing      正式 Coral · 第 9 步，检查 Git 签名设置和签名公钥指纹
  desktop      正式 Coral · 第 9 步，检查虚拟桌面、Tailscale 地址和 VNC 监听范围
  proxy        正式 Coral · 第 9 步，查看登录前的代理服务、TUN 和自动组（需已登记订阅和 Biri）
  recovery     Coral · 第 9 步，确认当前代和回退副本权限（sudo）
  cache        Fisher · 第一章，对照 Nix 信任配置和当前系统（可能联网）
  seed         Live 或 Coral · 第五章，查看源码快照里的维护脚本
  migration    Coral · 第七章，核对校园网凭据迁移（sudo）
  unit         完整仓库 · 练习一，校园网与侧聊单元测试
  syntax       完整仓库 · 练习二，预览维护命令并检查两种脚本语法
  shells       完整仓库 · 练习二，完整的安装、维护和回退模拟测试
  quick        完整仓库 · 练习二，只查教程示例、脚本同步和回退逻辑
  provision    完整仓库 · 练习四，临时身份、凭据包与 VNC 密钥隔离测试
MENU
    ;;
  version)
    grep -n fisher_ssh_pub ~/nixos-config/hosts/coral/provision.py
    grep -n 'knownHosts.*github' ~/nixos-config/hosts/coral/default.nix
    grep -n hasRepositorySecrets ~/nixos-config/hosts/coral/secrets.nix
    grep -n '^WIRED_STABLE' ~/nixos-config/hosts/coral/pku.py
    ;;
  live)
    ls -d /sys/firmware/efi/efivars
    which install-coral
    which gparted
    lsblk -o PATH,SIZE,MODEL,TYPE,PARTLABEL,PARTUUID,FSTYPE,MOUNTPOINTS
    ;;
  ventoy)
    lsblk -o NAME,KNAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS
    sudo dmsetup ls
    ;;
  bundle)
    findmnt --mountpoint /run/ventoy
    ls /run/ventoy/provision/coral/
    ;;
  disks)
    lsblk -o PATH,SIZE,MODEL,PARTLABEL,PARTTYPE,PARTUUID,FSTYPE,MOUNTPOINTS
    ;;
  boot)
    hostname
    findmnt -t btrfs,vfat -o TARGET,SOURCE,OPTIONS
    systemctl is-active home-manager-Topaz greetd sshd
    systemctl --failed
    ;;
  keys)
    sudo stat -c '%a %U:%G %n' /etc/ssh/ssh_host_ed25519_key /var/lib/sops/coral.yaml
    readlink -f ~/.ssh/github_id
    ssh-keygen -lf ~/.ssh/github_id.pub
    ssh-keygen -lf ~/.ssh/id_ed25519.pub
    ssh-keygen -lf /run/secrets/ssh-authorized-keys/Topaz
    ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
    ;;
  network)
    systemctl --no-pager status coral-pku.service
    systemctl --no-pager cat coral-pku.service
    sudo journalctl --no-pager -b -o short-monotonic -u coral-pku.service -n 30
    nmcli connection show --active
    nmcli -f GENERAL.DEVICE,GENERAL.CONNECTION,IP4.DNS device show
    curl -4 -I --max-time 15 https://www.baidu.com/
    ;;
  sshd)
    systemctl is-active sshd
    sudo sshd -T | grep -E '^(port|allowusers|authenticationmethods|permitrootlogin|passwordauthentication|kbdinteractiveauthentication|x11forwarding|allowtcpforwarding) '
    ip -4 addr
    ;;
  build)
    just eval-host Fisher
    just build-host Fisher
    just eval-host Coral
    just build-host Coral
    ;;
  ssh)
    ssh-keygen -lf ~/.ssh/id_ed25519.pub
    ssh-keygen -F coral -f /etc/ssh/ssh_known_hosts
    ssh -G coral
    ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o UpdateHostKeys=no coral hostname
    ;;
  lock)
    git rev-parse HEAD:flake.lock
    git hash-object flake.lock
    git diff HEAD -- flake.lock
    ;;
  hardware)
    (
      if [[ $(hostname) != Coral ]]; then
        echo '请在已安装的 Coral 上扫描硬件' >&2
        exit 1
      fi
      scan=$(nixos-generate-config --root /var/empty --show-hardware-config --no-filesystems) || exit 1
      [[ -n ${scan//[[:space:]]/} ]] || { echo '扫描结果为空' >&2; exit 1; }
      printf '%s\n' "$scan" | nixfmt -
    )
    ;;
  registered)
    nix eval --json .#nixosConfigurations.Coral.config.coral.hasRepositorySecrets
    ;;
  decrypt)
    hostname
    file=$(nix eval --raw .#nixosConfigurations.Coral.config.sops.defaultSopsFile)
    printf '%s\n' "$file"
    if [[ $(hostname) == Coral && $file =~ ^/nix/store/[a-z0-9]+-coral[.]yaml$ ]]; then
      sudo /run/current-system/sw/bin/env -i HOME=/var/empty \
        SOPS_AGE_SSH_PRIVATE_KEY_FILE=/etc/ssh/ssh_host_ed25519_key \
        /etc/profiles/per-user/Topaz/bin/sops decrypt "$file" >/dev/null && echo 'Coral 解密通过'
    else
      echo '请在 Coral 上核对正式密文路径' >&2
      false
    fi
    ;;
  signing)
    git config --get gpg.format
    git config --get user.signingkey
    git config --get commit.gpgsign
    git config --get tag.gpgsign
    ssh-keygen -lf ~/.ssh/github_sign.pub
    ;;
  desktop)
    systemctl is-active coral-desktop.service coral-wayvnc.service
    tailscale ip -4
    ss -ltn 'sport = :5900'
    ;;
  proxy)
    systemctl is-active coral-desktop.service clash-verge.service coral-clash.service
    coral-proxy --status
    ;;
  recovery)
    grep -F -e 'CoralInstall: using local recovery ciphertext' -e 'Coral: activation failed, keeping the previous' /run/current-system/activate
    sudo stat -c '%a %U:%G %n' /var/lib/sops/coral.yaml
    ;;
  cache)
    nix eval --json .#nixosConfigurations.Fisher.config.nix.settings.trusted-users
    nix eval --json .#nixosConfigurations.CoralInstall.config.nix.settings.trusted-users
    grep -E '^(trusted-users|substituters|extra-substituters) =' /etc/nix/nix.conf
    grep -E '^(trusted-public-keys|extra-trusted-public-keys) =' /etc/nix/nix.conf
    ;;
  seed)
    ls -l ~/nixos-config/justfile
    ls -l ~/nixos-config/shell/btrfs-recompress.nu ~/nixos-config/shell/btrfs-volume.sh
    ;;
  migration)
    sudo stat -c '%a %U:%G %n' /var/lib/coral-pku/credentials.cred
    sudo test ! -e /var/lib/coral-pku/credentials.json && echo '旧明文文件已移除'
    systemctl show coral-pku-migrate.service coral-pku.service -p Id -p ActiveState -p Result
    ;;
  unit)
    nix shell nixpkgs#python3 nixpkgs#networkmanager -c python3 -B -m unittest discover -s hosts/coral -v
    nix shell nixpkgs#python3 -c python3 -B -m unittest discover -s home/linux/ai -p test_codex_markless.py -v
    ;;
  syntax)
    just --list
    just --dry-run btrfs-recompress '中文 目录'
    just --dry-run btrfs-recompress-all include-tmp
    just --dry-run btrfs-recompress-all-nu include-tmp
    just --dry-run btrfs-compression-stats-nu
    just --dry-run btrfs-recompress-store-nu
    bash -n hosts/fisher/install-coral.sh
    bash -n shell/btrfs-volume.sh
    env -u FILE_PWD nu --no-config-file -c 'nu-check --debug shell/btrfs-recompress.nu'
    env -u FILE_PWD nu --no-config-file -c 'nu-check --debug shell/btrfs-volume.nu'
    env -u FILE_PWD nu --no-config-file -c 'nu-check --debug hosts/fisher/install-coral.nu'
    env -u FILE_PWD nu --no-config-file -c 'nu-check --debug utils.nu'
    ;;
  shells)
    nix shell nixpkgs#python3 -c python3 -B tests/test_coral_shells.py -v
    ;;
  quick)
    nix shell nixpkgs#python3 -c python3 -B tests/test_coral_shells.py Examples Recovery -v
    ;;
  provision)
    test -f tests/test_coral_provision.py && \
      nix shell nixpkgs#python3 nixpkgs#age nixpkgs#sops nixpkgs#openssh nixpkgs#mkpasswd nixpkgs#bash nixpkgs#openssl nixpkgs#jq -c python3 -B tests/test_coral_provision.py -v
    ;;
  *) echo '未知检查项，请不带参数查看菜单' >&2; exit 2 ;;
esac

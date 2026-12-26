"""Generate the two standalone check menus without executing any Org code."""
import argparse
import re
from pathlib import Path
from textwrap import indent

HERE = Path(__file__).resolve().parent
DOC = HERE.parents[1] / "docs/2026-12-23-coral-fisher-walkthrough.org"
HEADER = f"# Generated from {DOC.name}. Edit the named blocks, then run sync.py --write.\n"


def parse(text):
    table = text.split("#+name: coral-test-menu\n", 1)[1].split("\n\n", 1)[0]
    menu = {}
    for row in table.splitlines()[2:]:
        name, host, description = (cell.strip() for cell in row.strip("|").split("|"))
        if not re.fullmatch("[a-z][a-z0-9]*", name) or name in menu or name == "help":
            raise ValueError(f"Invalid or duplicate menu entry: {name}")
        menu[name] = f"  {name:12} {host} · {description}"

    # Only explicitly named checks belong in the scripts. Never run an Org block.
    blocks = {}
    for tag in re.finditer(r"^#\+name: coral-test-(.+)$", text, re.M):
        label = tag[1]
        if label == "menu":
            continue
        match = re.fullmatch(r"([a-z0-9]+)(?:-([1-9]\d*))?-(both|nu|bash)", label)
        if not match or match[1] not in menu:
            raise ValueError(f"Unlisted check: {label}")
        name, step, lang = match.groups()
        body = re.match(r"\n#\+caption: [^\n]+\n#\+begin_src (nu|bash)\n(.*?)^#\+end_src$",
                        text[tag.end():], re.M | re.S)
        if not body or body[1] != ("nu" if lang == "both" else lang) or not body[2].strip():
            raise ValueError(f"Invalid source block: {label}")
        for shell in (("bash", "nu") if lang == "both" else (lang,)):
            parts = blocks.setdefault((name, shell), [])
            if int(step or 1) != len(parts) + 1:
                raise ValueError(f"Duplicate or out-of-order block: {label}")
            parts.append(body[2])
    for name in menu:
        if not blocks.get((name, "nu")) or len(blocks[name, "nu"]) != len(blocks.get((name, "bash"), [])):
            raise ValueError(f"Missing or mismatched Bash/Nu blocks: {name}")
    return menu, blocks


def render(menu, blocks):
    help_text = "nu check.nu <名称>  /  bash check.sh <名称>\n" + "\n".join(menu.values())
    bash = "#!/usr/bin/env bash\n" + HEADER + """set -euo pipefail
if (( $# > 1 )); then echo '请选择一项检查' >&2; exit 2; fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.."
case "${1:-help}" in
  help|-h|--help)
    cat <<'MENU'
""" + help_text + "\nMENU\n    ;;\n"
    nu = "#!/usr/bin/env -S nu -n\n" + HEADER + """# 不带参数列出所有检查。一次只执行一项。
def main [item: string = 'help'] {
  cd ($env.FILE_PWD | path join '..' '..')
  match $item {
""" + f"    'help' => {{ print r#'{help_text}'# }}\n"
    for name in menu:
        bash += f"  {name})\n" + indent("".join(blocks[name, "bash"]), "    ") + "    ;;\n"
        nu += f"    '{name}' => {{\n" + indent("".join(blocks[name, "nu"]), "      ") + "    }\n"
    bash += """  *) echo '未知检查项，请不带参数查看菜单' >&2; exit 2 ;;
esac
"""
    nu += """    _ => { error make {msg: '未知检查项，请不带参数查看菜单'} }
  }
}
"""
    return {"check.sh": bash, "check.nu": nu}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="regenerate both files (default: check only)")
    args = parser.parse_args()
    menu, blocks = parse(DOC.read_text())
    for name, script in render(menu, blocks).items():
        path = HERE / name
        if args.write:
            path.write_text(script)
        elif not path.is_file() or path.read_bytes() != script.encode():
            raise SystemExit(f"{name} 与教程不同步，请运行 python3 installer/coral-test/sync.py --write")
    print(f"教程与 Bash、Nu 脚本一致，共 {len(menu)} 项检查")


if __name__ == "__main__":
    main()

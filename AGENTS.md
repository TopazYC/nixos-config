# Repository Guidelines

## Philosophy (Important)

- use nix flake and nix shell rather than installing things by nix profile.

## Project Memory

- 开始任务前，按需读取 docs/ 中与当前任务相关的文档。
- Smoothen 主会话及其侧聊先查 `docs/smoothen-handoff.org` 的相关条目。自 `eab2bb2`（含）起，所有提交的全部改动和临时计划调整都写入 `docs/smoothen-guide.org`（一句话概述、照做步骤、原理详解）。交接页只留影响后续工作的结论。
- `docs/2026-12-23-coral-fisher-walkthrough.org` 兼作 Coral 安装手册和逐提交学习教程。同步维护当前安装、恢复和验收流程。自 `952b9ec`（含，原 A 从 `724f26c` 起）逐提交讲解所有涉及 Coral、Fisher Live 或安装器的差异，含共享模块、锁文件、文档、测试及后来被替换或撤回的实现。按实际影响筛选，勿只看提交标题或目录。
- 两条历史都沿原分支延续到 `coral-dev` 最新提交，并覆盖已暂存、未暂存和未跟踪的相关文件。按交接页逐提交核对，面向零基础读者，标明提交号和文件路径，逐项讲清改前改后、用到的工具和语法、如何生效、怎样操作和验证、哪些尚未实测。未提交项单列，提交后归入对应版本。交叉内容在两处均可查，详解可互链。
- 修改或新增教程检查命令时，同步维护 `coral-test-menu` 表和对应的 `coral-test-*` 命名代码块。运行 `nix shell nixpkgs#python3 -c python3 installer/coral-test/sync.py --write` 重新生成 Bash 和 Nu 两版，再用 `nu installer/coral-test/check.nu quick` 验证。不要单独改生成文件，也不要把安装、写盘或部署步骤编入检查。
- 不要无差别扫描整个工程或读取全部历史文档。
- 完成有实质性变更的任务后，检查是否需要更新相关文档。
- 记录重要设计决策、用户偏好、已验证的解决方案和已知问题。
- 将实验或测试中值得复用的结论写入 docs/ 的相关文档，注明验证日期、软件版本、适用场景和关键配置，简述验证方法、观察结果和适用边界。有可复用的测试代码时，附上路径或运行命令。
- 遇到相同问题时先核对已有结论的适用条件，避免重复实验。版本或场景变化可能影响结论时，只复验受影响的部分并更新文档。
- 不记录无价值的试错过程和临时日志。
- 以实际源码为准，及时修正过时的文档。


## Project Structure

- `flake.nix` declares inputs, and `flake.lock` pins them. `outputs/` assembles flake outputs. The `Fisher` host is defined in `outputs/x86_64-linux/src/fisher.nix`.
- Put host and hardware settings in `hosts/fisher/`, reusable system modules in `modules/`, and user configuration in `home/`. `home/hosts/fisher.nix` selects the Home Manager modules for Fisher.
- Put package overrides in `overlays/` and application sandbox definitions in `hardening/`. Operational notes live in `docs/`, and shared assets such as fonts live in `assets/`.

## Build and Development

Run commands from the repository root. The recipes use Nushell. If needed, enter a shell with `nix shell nixpkgs#just nixpkgs#nushell`.

- `just --list` shows the available recipes.
- `just eval-host Fisher` evaluates the host configuration and resolves the system derivation.
- `just build-host Fisher` builds the system closure without activating it.
- `just local` builds and switches the running host. Use it when you intend to activate the configuration.

## Style and Naming

Use two-space indentation for Nix and run `nixfmt` on changed Nix files. `just fmt` formats the whole tree. Follow nearby module conventions, using `default.nix` as a directory entry point and descriptive kebab-case filenames such as `zotero-translation-server.nix`. Use the exact, case-sensitive host name `Fisher` in flake commands.

## Validation

Evaluate the affected host first. Build it for changes involving packages, overlays, or system services. The `just test` recipe references the currently disabled `evalTests` output. For runtime changes, record a focused check, such as inspecting the affected systemd unit after activation. Host evaluation may require SSH access to private flake inputs. Keep credentials out of source files and review output.

## Commits and Pull Requests

Use short, imperative commit subjects with an optional scope, following recent examples such as `feat(niri): add command palette bound to Mod+P`. In pull requests, summarize the change, identify affected hosts or modules, and report validation results. Link related issues when available and include screenshots for visible desktop changes.

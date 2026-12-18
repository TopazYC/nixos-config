# Repository Guidelines

## Philosophy (Important)

- use nix flake and nix shell rather than installing things by nix profile.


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

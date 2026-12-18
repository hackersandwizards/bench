# Day-to-day and maintenance commands; each wraps a script in bin/ or linux/bin/.

# Pass recipe arguments as "$@" to preserve quoting and literal ~/ paths.
set positional-arguments

# List the recipes
default:
    @just --list

# Run the test suite
test:
    ./bin/bench-test

# Ruff and shellcheck on the files the Git hooks check
lint:
    #!/usr/bin/env bash
    set -euo pipefail
    ruff=(ruff)
    command -v ruff >/dev/null || ruff=(uvx ruff)
    # Same two file lists as .githooks/pre-push.
    git ls-files -z -- '*.py' | xargs -0 "${ruff[@]}" check --
    git grep -Ilz -E '^#!.*[/ ](python([0-9.]+)?( |$)|uv run .*--script( |$))' -- ':!*.py' | xargs -0 "${ruff[@]}" check --
    # Same classification as .githooks/pre-commit: *.sh and bash shebangs, never zsh.
    sh_files=()
    while IFS= read -r -d '' f; do
      [[ -f $f ]] || continue
      shebang=; IFS= read -r shebang < "$f" || true
      case $shebang in
        '#!'*bash*) sh_files+=("$f") ;;
        '#!'*zsh*) ;;
        *) [[ $f == *.sh ]] && sh_files+=("$f") ;;
      esac
    done < <(git ls-files -z)
    shellcheck -x "${sh_files[@]}"
    echo "shellcheck: ${#sh_files[@]} files clean"

# Check the machine setup and missing logins
doctor:
    ./bin/bench-doctor

# Upgrade packages, mise tools, globals and Stow links
update:
    ./bin/bench-update

# Preview what bench-clean would remove
clean:
    ./bin/bench-clean --dry-run

# Clear caches and stale temp entries
clean-apply:
    ./bin/bench-clean

# Report package drift or inventory (read-only)
export:
    ./bin/bench-export

# Linux: verify Limine boots the installed kernel
check-boot:
    ./linux/bin/bench-system-update check-boot

# Preview a migration from .bench-migrate or the given flags
migrate-plan *args:
    ./bin/bench-migrate plan "$@"

# Linux: start, inspect or stop the isolated browser
remote-browser *args:
    ./linux/bin/bench-remote-browser "$@"

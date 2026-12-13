# List available recipes
default:
    @just --list

# Generate the documentation website in docs/ (served by GitHub Pages)
gen_docs:
    uv run pdoc dumont -o docs
    touch docs/.nojekyll

# Generate the docs, then serve them at http://localhost:<port>
serve_docs port="8000": gen_docs
    uv run python -m http.server {{port}} --directory docs

# Create a scratch uv project in DIRECTORY (outside this repo) with dumont installed from BRANCH of this local repo
dev_setup DIRECTORY BRANCH="main":
    #!/usr/bin/env bash
    set -euo pipefail
    repo="$(realpath "{{justfile_directory()}}")"
    target="$(realpath -m "{{DIRECTORY}}")"
    if [[ "$target" == "$repo" || "$target" == "$repo"/* ]]; then
        echo "error: '$target' is inside the dumont repository ($repo); choose a location outside it" >&2
        exit 1
    fi
    if ! git -C "$repo" rev-parse --verify --quiet "refs/heads/{{BRANCH}}" >/dev/null; then
        echo "error: branch '{{BRANCH}}' does not exist in $repo" >&2
        exit 1
    fi
    mkdir -p "$target"
    cd "$target"
    if [[ ! -f pyproject.toml ]]; then
        uv init --bare
    fi
    uv add "dumont @ git+file://$repo@{{BRANCH}}"
    cp "$repo/dev/dev_justfile" justfile
    echo "Dev environment ready in $target (dumont from branch {{BRANCH}})"

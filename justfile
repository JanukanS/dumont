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

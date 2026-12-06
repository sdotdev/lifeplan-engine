#!/usr/bin/env sh
# Install the leak-check pre-commit hook into this clone.
set -e
root="$(git rev-parse --show-toplevel)"
git -C "$root" config core.hooksPath hooks
chmod +x "$root/hooks/pre-commit"
echo "pre-commit hook installed (core.hooksPath=hooks)"

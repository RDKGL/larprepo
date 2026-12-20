#!/usr/bin/env bash
set -euo pipefail

# Build all packages in pkgbuilds/ and regenerate the x86_64 pacman repo for GitHub Raw hosting
if [[ "$EUID" -eq 0 ]]; then
    echo "Ошибка: makepkg нельзя запускать от root. Запустите от обычного пользователя."
    exit 1
fi

REPO_ROOT="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
X86_DIR="$REPO_ROOT/x86_64"
mkdir -p "$X86_DIR"

for pkgdir in "$REPO_ROOT"/pkgbuilds/*; do
    [[ -f "$pkgdir/PKGBUILD" ]] || continue
    echo "[larprepo] Building $(basename "$pkgdir")..."
    (
        cd "$pkgdir"
        rm -rf pkg src ./*.pkg.tar.*
        makepkg -df --noconfirm
        cp -f ./*.pkg.tar.* "$X86_DIR/"
        rm -rf pkg src ./*.pkg.tar.*
    )
done

echo "[larprepo] Updating pacman repository database..."
rm -f "$X86_DIR"/larprepo.db* "$X86_DIR"/larprepo.files*
repo-add "$X86_DIR/larprepo.db.tar.gz" "$X86_DIR"/*.pkg.tar.*

# IMPORTANT for GitHub Raw hosting:
# raw.githubusercontent.com serves symlinks as plain text, so replace .db/.files symlinks with real copies!
rm -f "$X86_DIR/larprepo.db" "$X86_DIR/larprepo.files"
cp "$X86_DIR/larprepo.db.tar.gz" "$X86_DIR/larprepo.db"
cp "$X86_DIR/larprepo.files.tar.gz" "$X86_DIR/larprepo.files"

echo ""
echo "[larprepo] Done! Ready to git commit & push:"
ls -lh "$X86_DIR"

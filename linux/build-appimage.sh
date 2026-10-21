#!/usr/bin/env bash
# Build the Tk app with PyInstaller and wrap it in an AppImage.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV="$ROOT/work/venv-app"
PYINSTALLER="$VENV/bin/pyinstaller"
TOOL="$ROOT/work/toolchain/appimagetool-x86_64.AppImage"
OUT="$ROOT/dist/AJAZZ-AK820-x86_64.AppImage"

if [[ ! -x "$PYINSTALLER" ]]; then
  echo "==> creating build venv"
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --upgrade pip pyinstaller
fi

if ! "$VENV/bin/python" -c "import PIL" 2>/dev/null; then
  echo "==> installing Pillow for the screen effect"
  "$VENV/bin/pip" install pillow
fi

echo "==> PyInstaller build"
rm -rf "$ROOT/build/AJAZZ-AK820" "$ROOT/dist/AJAZZ-AK820"
"$PYINSTALLER" \
  --noconfirm --clean --windowed \
  --name AJAZZ-AK820 \
  --icon "$ROOT/linux/ak820/ak820.png" \
  --add-data "$ROOT/data/layout.json:data" \
  --add-data "$ROOT/linux/ak820/ak820.png:data" \
  --add-data "$ROOT/linux/60-ak820.rules:data" \
  --hidden-import ak820.gui \
  --hidden-import PIL.Image \
  --collect-submodules ak820 \
  --paths "$ROOT/linux" \
  "$ROOT/linux/ak820_main.py"

APPDIR="$ROOT/build/AppDir"
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin"
cp -a "$ROOT/dist/AJAZZ-AK820" "$APPDIR/usr/bin/"
cp "$ROOT/linux/ak820.desktop" "$APPDIR/ajazz-ak820.desktop"
cp "$ROOT/linux/ak820/ak820.png" "$APPDIR/ajazz-ak820.png"
cat > "$APPDIR/AppRun" <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/AJAZZ-AK820/AJAZZ-AK820" "$@"
EOF
chmod +x "$APPDIR/AppRun"

if [[ ! -x "$TOOL" ]]; then
  echo "==> downloading appimagetool"
  mkdir -p "$(dirname "$TOOL")"
  curl -L --fail --max-time 300 \
    -o "$TOOL" \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
  chmod +x "$TOOL"
fi

echo "==> packaging AppImage"
mkdir -p "$ROOT/dist"
# Write a temp file and rename it.  Replacing a running AppImage directly
# fails with ETXTBSY; rename swaps the directory entry while the old process
# keeps its inode.
TMP_OUT="$OUT.tmp"
rm -f "$TMP_OUT"
ARCH=x86_64 "$TOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$TMP_OUT"
mv -f "$TMP_OUT" "$OUT"

echo "==> built $OUT"
echo "==> selftest"
"$OUT" --appimage-extract-and-run selftest | tail -6

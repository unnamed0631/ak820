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

echo "==> pruning unused runtime"
RUNTIME="$ROOT/dist/AJAZZ-AK820/_internal"
BEFORE_SIZE="$(du -sh "$ROOT/dist/AJAZZ-AK820" | cut -f1)"
rm -rf "$RUNTIME/_tcl_data/graphviz"
find "$RUNTIME" -maxdepth 1 -type f \( \
  -name 'libgd.so.*' -o \
  -name 'libheif.so.*' -o \
  -name 'libde265.so.*' -o \
  -name 'libx265.so.*' -o \
  -name 'libaom.so.*' -o \
  -name 'libSvtAv1Enc.so.*' -o \
  -name 'librav1e.so.*' -o \
  -name 'libdav1d.so.*' -o \
  -name 'libx264.so.*' -o \
  -name 'libopenh264.so.*' -o \
  -name 'libyuv.so*' -o \
  -name 'libavif.so.*' -o \
  -name 'libwebp*.so*' -o \
  -name 'libsharpyuv.so.*' \
\) -delete
find "$RUNTIME/PIL" -maxdepth 1 -type f \( \
  -name '_avif*.so' -o \
  -name '_webp*.so' \
\) -delete
find "$RUNTIME/pillow.libs" -maxdepth 1 -type f \( \
  -name 'libavif-*.so*' -o \
  -name 'libwebp*.so*' -o \
  -name 'libsharpyuv-*.so*' \
\) -delete
AFTER_SIZE="$(du -sh "$ROOT/dist/AJAZZ-AK820" | cut -f1)"
echo "    bundle: $BEFORE_SIZE -> $AFTER_SIZE"

echo "==> checking bundled libraries"
missing=0
while IFS= read -r -d '' lib; do
  if ldd "$lib" 2>/dev/null | grep -q 'not found'; then
    echo "    missing dependency in $lib" >&2
    ldd "$lib" 2>/dev/null | grep 'not found' >&2
    missing=1
  fi
done < <(find "$ROOT/dist/AJAZZ-AK820" -type f -name '*.so*' -print0)
if [[ "$missing" -ne 0 ]]; then
  echo "unresolved bundled libraries" >&2
  exit 1
fi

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
echo "==> image selftest"
"$OUT" --appimage-extract-and-run image-selftest
echo "==> selftest"
"$OUT" --appimage-extract-and-run selftest | tail -6

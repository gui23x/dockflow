#!/usr/bin/env bash
set -euo pipefail

APP_NAME="dockflow"
BUNDLE_ID="com.dockflow.app"

ICON_PNG="${1:-}"
if [[ -z "$ICON_PNG" ]]; then
  for candidate in "icon.png" "assets/icon.png" "dockflow.png"; do
    if [[ -f "$candidate" ]]; then
      ICON_PNG="$candidate"
      break
    fi
  done
fi

if [[ -z "$ICON_PNG" || ! -f "$ICON_PNG" ]]; then
  echo "❌ Informe o caminho da imagem PNG do ícone."
  echo "   Uso: ./build_app.sh caminho/para/icone.png"
  exit 1
fi

ENTRY_SRC="${2:-}"
if [[ -z "$ENTRY_SRC" ]]; then
  if [[ -f "src/dockflow/__init__.py" ]]; then
    ENTRY_SRC="src/dockflow/__init__.py"
  elif [[ -f "dockside_oss.py" ]]; then
    ENTRY_SRC="dockside_oss.py"
  else
    echo "❌ Não encontrei src/dockflow/__init__.py nem dockside_oss.py."
    echo "   Uso: ./build_app.sh icone.png caminho/para/arquivo.py"
    exit 1
  fi
fi

echo "🎨 Gerando ícone .icns a partir de '$ICON_PNG'..."
BUILD_TMP="$(mktemp -d)"
trap 'rm -rf "$BUILD_TMP"' EXIT

ICONSET_DIR="$BUILD_TMP/${APP_NAME}.iconset"
ICNS_FILE="$BUILD_TMP/${APP_NAME}.icns"
mkdir -p "$ICONSET_DIR"

make_icon() {
  sips -z "$1" "$1" -s format png "$ICON_PNG" --out "$ICONSET_DIR/$2" >/dev/null
}

make_icon 16   "icon_16x16.png"
make_icon 32   "icon_16x16@2x.png"
make_icon 32   "icon_32x32.png"
make_icon 64   "icon_32x32@2x.png"
make_icon 128  "icon_128x128.png"
make_icon 256  "icon_128x128@2x.png"
make_icon 256  "icon_256x256.png"
make_icon 512  "icon_256x256@2x.png"
make_icon 512  "icon_512x512.png"
make_icon 1024 "icon_512x512@2x.png"

iconutil -c icns "$ICONSET_DIR" -o "$ICNS_FILE"

LAUNCHER_PY="$BUILD_TMP/run_${APP_NAME}.py"
EXTRA_PATHS=()
if [[ "$ENTRY_SRC" == *"src/dockflow/__init__.py" ]]; then
  EXTRA_PATHS=(--paths "src")
  cat > "$LAUNCHER_PY" <<'EOF'
from dockflow import main
if __name__ == "__main__":
    main()
EOF
else
  cp "$ENTRY_SRC" "$LAUNCHER_PY"
fi

PYI_CMD=()
if command -v uv >/dev/null 2>&1; then
  echo "📦 Empacotando com uv + PyInstaller + frameworks PyObjC..."
  PYI_CMD=(
    uv run
    --with pyinstaller
    --with pyobjc-framework-Cocoa
    --with pyobjc-framework-Quartz
    --with pyobjc-framework-QuickLookThumbnailing
    --with pyobjc-framework-ApplicationServices
    pyinstaller
  )
elif [[ -x ".venv/bin/python" ]]; then
  echo "📦 Empacotando com .venv..."
  .venv/bin/python -m pip install --quiet \
    pyinstaller pyobjc-framework-Cocoa pyobjc-framework-Quartz \
    pyobjc-framework-QuickLookThumbnailing pyobjc-framework-ApplicationServices
  PYI_CMD=(.venv/bin/python -m PyInstaller)
else
  echo "📦 Empacotando com python3..."
  python3 -m pip install --quiet \
    pyinstaller pyobjc-framework-Cocoa pyobjc-framework-Quartz \
    pyobjc-framework-QuickLookThumbnailing pyobjc-framework-ApplicationServices
  PYI_CMD=(python3 -m PyInstaller)
fi

rm -rf "build/${APP_NAME}" "dist/${APP_NAME}" "dist/${APP_NAME}.app" "${APP_NAME}.spec"

"${PYI_CMD[@]}" \
  --noconfirm \
  --clean \
  --windowed \
  --onedir \
  --name "$APP_NAME" \
  --icon "$ICNS_FILE" \
  "${EXTRA_PATHS[@]}" \
  --collect-all objc \
  --collect-all Cocoa \
  --collect-all AppKit \
  --collect-all Foundation \
  --collect-all Quartz \
  --collect-all QuickLookThumbnailing \
  --collect-all ApplicationServices \
  --collect-all PyObjCTools \
  "$LAUNCHER_PY"

APP_BUNDLE="dist/${APP_NAME}.app"
PLIST="$APP_BUNDLE/Contents/Info.plist"

echo "⚙️  Ajustando Info.plist..."
/usr/libexec/PlistBuddy -c "Set :CFBundleName $APP_NAME" "$PLIST" 2>/dev/null || \
  /usr/libexec/PlistBuddy -c "Add :CFBundleName string $APP_NAME" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleDisplayName $APP_NAME" "$PLIST" 2>/dev/null || \
  /usr/libexec/PlistBuddy -c "Add :CFBundleDisplayName string $APP_NAME" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :CFBundleIdentifier $BUNDLE_ID" "$PLIST" 2>/dev/null || \
  /usr/libexec/PlistBuddy -c "Add :CFBundleIdentifier string $BUNDLE_ID" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :LSUIElement true" "$PLIST" 2>/dev/null || \
  /usr/libexec/PlistBuddy -c "Add :LSUIElement bool true" "$PLIST"
/usr/libexec/PlistBuddy -c "Set :NSHighResolutionCapable true" "$PLIST" 2>/dev/null || \
  /usr/libexec/PlistBuddy -c "Add :NSHighResolutionCapable bool true" "$PLIST"

DEST_APP="/Applications/${APP_NAME}.app"
echo "🚀 Instalando em $DEST_APP..."
pkill -x "$APP_NAME" >/dev/null 2>&1 || true
sleep 0.4
rm -rf "$DEST_APP"
cp -R "$APP_BUNDLE" "$DEST_APP"

xattr -cr "$DEST_APP"
codesign --force --deep --sign - "$DEST_APP"

rm -rf "build" "${APP_NAME}.spec"

echo "🧪 Testando abertura do app..."
open "$DEST_APP"
sleep 2

if pgrep -x "$APP_NAME" >/dev/null 2>&1; then
  echo "✅ $APP_NAME está rodando em /Applications/${APP_NAME}.app!"
else
  echo "⚠️  O app fechou logo após abrir. Últimas linhas do log:"
  tail -n 30 "$HOME/Library/Logs/dockflow.log" 2>/dev/null || true
  echo ""
  echo "💡 Dica: teste direto no terminal para ver erros de importação:"
  echo "   \"$DEST_APP/Contents/MacOS/$APP_NAME\""
fi
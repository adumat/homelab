#!/bin/bash
set -euo pipefail

# Same schematic as the installer image (`just talos gen-schematic-id`): a maintenance-mode
# kernel older than the cluster can reject a machine config that uses newer documents.
VERSION=$(yq -e '.talosVersion' /work/talos/talenv.yaml)
SCHEMATIC_ID=$(yq -e '.schematic' /work/talos/talconfig.yaml \
  | curl -sfX POST --data-binary @- https://factory.talos.dev/schematics \
  | yq -p json -e '.id')
[[ "$SCHEMATIC_ID" =~ ^[0-9a-f]{64}$ ]] || { echo "bad schematic ID: '${SCHEMATIC_ID}'" >&2; exit 1; }

ASSETS_DIR="/assets"
TALOS_DIR="$ASSETS_DIR/talos"
STAMP="$VERSION $SCHEMATIC_ID"

mkdir -p "$TALOS_DIR"

if [ "$(cat "$TALOS_DIR/STAMP" 2>/dev/null)" = "$STAMP" ]; then
  echo "Talos assets already downloaded ($STAMP)"
else
  echo "Downloading Talos assets ($STAMP)..."
  for f in kernel-amd64 kernel-arm64 initramfs-amd64.xz initramfs-arm64.xz; do
    # matchbox serves this directory live: never expose a half-written file.
    curl -fL -o "$TALOS_DIR/$f.tmp" "https://factory.talos.dev/image/$SCHEMATIC_ID/$VERSION/$f"
    mv "$TALOS_DIR/$f.tmp" "$TALOS_DIR/$f"
  done
  echo "$VERSION" > "$TALOS_DIR/TALOS_VERSION.txt"
  echo "$STAMP" > "$TALOS_DIR/STAMP"
fi

# iPXE assets
if [ -f "$ASSETS_DIR/ipxe.efi" ] && [ -f "$ASSETS_DIR/undionly.kpxe" ]; then
  echo "iPXE assets already present."
else
  echo "Downloading iPXE assets..."
  curl -L -o "$ASSETS_DIR/ipxe.efi" "https://boot.ipxe.org/ipxe.efi"
  curl -L -o "$ASSETS_DIR/undionly.kpxe" "https://boot.ipxe.org/undionly.kpxe"
fi

echo "Asset download completed."

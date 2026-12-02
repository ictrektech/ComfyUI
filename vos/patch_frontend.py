"""Patch the pinned frontend bundle for the VOS integration.

Runs at image build (docker/Dockerfile.vos) and again inside a running vos-dev
container, so every patch is idempotent: an anchor whose replacement is already
present is skipped instead of failing. Pinned chunk names make the anchors
version-specific; the version guard stays the single place to re-check them.
"""
from importlib.metadata import distribution
from pathlib import Path

PINNED = "1.58.5"
DISPATCHER = "missingModelMetadata-DdJ7s-5P.js"
SCANNER = "missingModelScan-C_pOtMoV.js"

# 1.58.5 renders the vertical sidebar rail from this fixed allow-list, so a tab
# registered by vos/compute.js through extensionManager.registerSidebarTab() is
# reachable only from the command palette. Without the entry the tab is
# registered but never gets an icon.
SIDEBAR_RAIL = '"visible-tab-ids":[`assets`,`apps`]'
SIDEBAR_RAIL_PATCHED = '"visible-tab-ids":[`assets`,`apps`,`vos-compute`]'

DOWNLOAD_BROWSER = 'if(r.host===`browser`)return openUrlInNewTab(e.url,e.name),{status:`browser-requested`}'
DOWNLOAD_BROWSER_PATCHED = (
    'if(r.host===`browser`){if(window.vosComfyModelDownload)window.vosComfyModelDownload(e);'
    'else openUrlInNewTab(e.url,e.name);return{status:`browser-requested`}}'
)
DOWNLOADABLE = "function isModelDownloadable(e){"
DOWNLOADABLE_PATCHED = (
    "function isModelDownloadable(e){if(window.vosComfyModelDownload"
    '&&/^https:\\/\\/(huggingface\\.co|(www\\.)?modelscope\\.cn)\\//.test(e.url)'
    '&&(e.directory===\x60diffusers\x60||/\\.(safetensors|sft|gguf|ckpt|pt|pth|bin|onnx)$/i.test(e.name)))return!0;'
)
SCAN_COMBO = "function scanComboWidget(e,t,n,r){let i=e.valueWidget.value;if(typeof i!=\x60string\x60||!i.trim()||!isModelFileName(i))return null;"
DIFFUSERS_DIRECTORY = "isAssetSupported:a,name:i,directory:n?.(e.nodeType)"


def apply(source, anchor, replacement, label):
    """Return (source, changed) for one anchor, skipping an applied patch."""
    if replacement in source:
        print(f"patch_frontend: {label}: already applied")
        return source, False
    if source.count(anchor) != 1:
        raise SystemExit(f"Could not identify {label}")
    print(f"patch_frontend: {label}: patched")
    return source.replace(anchor, replacement, 1), True


def patch(path, patches):
    source = path.read_text()
    changed = False
    for anchor, replacement, label in patches:
        source, applied = apply(source, anchor, replacement, label)
        changed |= applied
    if changed:
        path.write_text(source)


def locate(assets, needle):
    """Find the single chunk that still carries a minified anchor."""
    hits = [path for path in assets.glob("*.js") if needle.encode() in path.read_bytes()]
    if len(hits) != 1:
        raise SystemExit(f"Expected one frontend chunk containing {needle!r}, found {len(hits)}")
    return hits[0]


def main():
    package = distribution("comfyui-frontend-package")
    if package.version != PINNED:
        raise SystemExit(f"Review the VOS frontend patches for {package.version}; they are written for {PINNED}")
    assets = package.locate_file("comfyui_frontend_package/static/assets")
    patch(assets / DISPATCHER, [
        (DOWNLOAD_BROWSER, DOWNLOAD_BROWSER_PATCHED, "model download browser hand-off"),
        (DOWNLOADABLE, DOWNLOADABLE_PATCHED, "model download availability"),
    ])
    patch(assets / SCANNER, [
        (SCAN_COMBO, SCAN_COMBO.replace("!isModelFileName(i)",
            "(!isModelFileName(i)&&!(window.vosComfyModelDownload&&e.nodeType===\x60DiffusersLoader\x60"
            "&&e.definitionWidgetName===\x60model_path\x60))"), "Diffusers widget scanner"),
        (DIFFUSERS_DIRECTORY, DIFFUSERS_DIRECTORY.replace("directory:n?",
            "directory:e.nodeType===\x60DiffusersLoader\x60?\x60diffusers\x60:n?"), "combo widget directory"),
    ])
    # Locate by the prop name, not the anchor: the anchor disappears once patched.
    patch(locate(assets, '"visible-tab-ids":'), [
        (SIDEBAR_RAIL, SIDEBAR_RAIL_PATCHED, "sidebar rail allow-list"),
    ])


if __name__ == "__main__":
    main()

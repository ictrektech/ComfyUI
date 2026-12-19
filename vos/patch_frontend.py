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
WIDGET_SELECT = "WidgetSelect-BiVAzD8P.js"
TREE_UTIL = "treeUtil-DQP-z4_o.js"

# 1.58.5 renders the vertical sidebar rail from this fixed allow-list, so a tab
# registered by vos/remote-compute/compute through extensionManager.registerSidebarTab() is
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

WIDGET_OPTIONS = (
    "let O=h(()=>(r.value,resolveValues(_.value?.values).map(({rawValue:e,value:t})"
    "=>({label:getOptionLabel(t),rawValue:e,value:t})))),"
)
WIDGET_OPTIONS_PATCHED = (
    "let O=h(()=>{let d=_.value?.disabledValues;return(r.value,resolveValues(_.value?.values)"
    ".map(({rawValue:e,value:t})=>({label:getOptionLabel(t),rawValue:e,value:t,"
    "disabled:typeof d===`function`?!!d(t):Array.isArray(d)?d.includes(t):"
    "d instanceof Set?d.has(t):!1})))}),"
)
WIDGET_SELECT_OPTION = "function selectOption(e){e&&(t.value=e.rawValue,"
WIDGET_SELECT_OPTION_PATCHED = "function selectOption(e){e&&!e.disabled&&(t.value=e.rawValue,"
WIDGET_OPTION_ITEM = (
    'y(b(ie),{value:e,"text-value":e.label,class:f(b(U)(`flex h-8 w-full cursor-pointer '
    'items-center justify-between gap-3 rounded-sm p-2 outline-none select-none`,'
    '`hover:bg-secondary data-highlighted:bg-secondary`,'
    '`data-[state=checked]:bg-primary/20 data-[state=checked]:hover:bg-primary/20 '
    'data-[state=checked]:data-highlighted:bg-primary/30`))}'
)
WIDGET_OPTION_ITEM_PATCHED = (
    'y(b(ie),{value:e,"text-value":e.label,disabled:e.disabled,class:f(b(U)(`flex h-8 w-full '
    'cursor-pointer items-center justify-between gap-3 rounded-sm p-2 outline-none select-none`,'
    '`hover:bg-secondary data-highlighted:bg-secondary`,'
    '`data-[state=checked]:bg-primary/20 data-[state=checked]:hover:bg-primary/20 '
    'data-[state=checked]:data-highlighted:bg-primary/30`,'
    'e.disabled&&`cursor-not-allowed opacity-40 hover:bg-transparent data-highlighted:bg-transparent`))}'
)
COMBO_MENU_ITEM = "i.addItem(t,toContextMenuValue(e,t),r)"
COMBO_MENU_ITEM_PATCHED = (
    "i.addItem(t,(d=>typeof d===`function`?d(String(e)):Array.isArray(d)?d.includes(String(e)):"
    "d instanceof Set?d.has(String(e)):!1)(this.options.disabledValues)"
    "?{content:t,value:e,disabled:!0}:toContextMenuValue(e,t),r)"
)
COMBO_CHANGE = (
    "tryChangeValue(e,t){let n=this.getValues(t.node),r=toArray(n);t.canvas.last_mouseclick=0;"
    "let a=(Array.isArray(n)?je(r,this.value):r.indexOf(String(this.value)))+e,o=i(a,0,r.length-1),"
    "s=Array.isArray(n)?n[o]:o;this.setValue(s,t)}"
)
COMBO_CHANGE_PATCHED = (
    "tryChangeValue(e,t){let n=this.getValues(t.node),r=toArray(n),d=this.options.disabledValues,"
    "dis=x=>typeof d===`function`?!!d(String(x)):Array.isArray(d)?d.includes(String(x)):"
    "d instanceof Set?d.has(String(x)):!1;t.canvas.last_mouseclick=0;"
    "let a=(Array.isArray(n)?je(r,this.value):r.indexOf(String(this.value)))+e;"
    "for(let k=0;k<r.length;k++){a=i(a,0,r.length-1);let s=Array.isArray(n)?r[a]:a;"
    "if(!dis(s)){this.setValue(s,t);return}a+=e}}"
)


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
    patch(assets / WIDGET_SELECT, [
        (WIDGET_OPTIONS, WIDGET_OPTIONS_PATCHED, "disabled combo options"),
        (WIDGET_SELECT_OPTION, WIDGET_SELECT_OPTION_PATCHED, "ignore disabled combo selection"),
        (WIDGET_OPTION_ITEM, WIDGET_OPTION_ITEM_PATCHED, "disabled combo option rendering"),
    ])
    patch(assets / TREE_UTIL, [
        (COMBO_MENU_ITEM, COMBO_MENU_ITEM_PATCHED, "disabled canvas combo options"),
        (COMBO_CHANGE, COMBO_CHANGE_PATCHED, "skip disabled canvas combo options"),
    ])
    # Locate by the prop name, not the anchor: the anchor disappears once patched.
    patch(locate(assets, '"visible-tab-ids":'), [
        (SIDEBAR_RAIL, SIDEBAR_RAIL_PATCHED, "sidebar rail allow-list"),
    ])


if __name__ == "__main__":
    main()

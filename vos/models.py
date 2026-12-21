"""Read-only projection of ready Model Hub weights into native ComfyUI folders."""
import asyncio
import json
import logging
import lzma
import re
import zipfile
import zlib
from pathlib import Path

import aiohttp

CATEGORIES = frozenset("""
checkpoints clip_vision controlnet diffusion_models embeddings loras text_encoders
upscale_models style_models vae vae_approx hypernetworks gligen photomaker model_patches
audio_encoders latent_upscale_models background_removal frame_interpolation
geometry_estimation detection optical_flow
""".split())
ALIASES = {"clip": "text_encoders", "unet": "diffusion_models", "t2i_adapter": "controlnet",
           "unet_gguf": "diffusion_models", "clip_gguf": "text_encoders"}
WEIGHT_EXTENSIONS = frozenset({".safetensors", ".sft", ".gguf", ".ckpt", ".pt", ".pth", ".bin", ".onnx"})


def diffusers_ready(path):
    if not (path / "model_index.json").is_file():
        return False
    for name in ("unet", "vae", "text_encoder"):
        component = path / name
        direct = [p for p in component.glob("*")
                  if p.name in {"diffusion_pytorch_model.safetensors", "diffusion_pytorch_model.fp16.safetensors",
                                "diffusion_pytorch_model.bin", "diffusion_pytorch_model.fp16.bin",
                                "model.safetensors", "model.fp16.safetensors", "pytorch_model.bin",
                                "pytorch_model.fp16.bin"}]
        if any(p.is_file() for p in direct):
            continue
        for index in sorted(component.glob("*.index.json")):
            try:
                if index.stat().st_size > 16 * 1024 * 1024:
                    continue
                mapping = json.loads(index.read_text()).get("weight_map")
                if not mapping or not isinstance(mapping, dict):
                    continue
                directory = component.resolve()
                shards = {(directory / file).resolve() for file in mapping.values()}
                if all(p.is_relative_to(directory) and p.suffix in {".safetensors", ".bin"} and p.is_file()
                       for p in shards):
                    break
            except (OSError, TypeError, ValueError, AttributeError):
                continue
        else:
            return False
    return True


_UPSCALE_BODIES = (
    "body.0.rdb",
    "layers.0.residual_group",
    "layers.0.blocks",
    "layers.0.residual_block",
)
_COMPACT_BODY = re.compile(r"body\.\d+\.(?:weight|bias)")
_TORCH_SUFFIXES = {".pth", ".pt", ".ckpt", ".bin"}


def _upscale_layout(keys):
    keys = {key.removeprefix("module.").removeprefix("_orig_mod.") for key in keys}
    if {"conv_first.weight", "conv_last.weight"} <= keys and any(
        key.startswith(_UPSCALE_BODIES) for key in keys
    ):
        return True
    # SRVGGNetCompact (realesr-animevideov3) has only body.N.weight/bias tensors.
    return bool(keys) and all(_COMPACT_BODY.fullmatch(key) for key in keys)


def _upscale_pickle(data):
    if (b"conv_first.weight" in data and b"conv_last.weight" in data
            and any(marker.encode() in data for marker in _UPSCALE_BODIES)):
        return True
    return all(marker in data for marker in (b"body.0.weight", b"body.0.bias", b"body.2.weight", b"body.2.bias"))


def _checkpoint_pickle(data):
    return (b"model.diffusion_model." in data and b"first_stage_model." in data
            and (b"cond_stage_model." in data or b"conditioner." in data))


def torch_category(file):
    # PyTorch zip checkpoints keep state-dict key names in data.pkl; legacy pickle saves keep them in the header.
    try:
        with zipfile.ZipFile(file) as archive:
            entry = next((item for item in archive.infolist() if item.filename in {"data.pkl", "archive/data.pkl"}
                          or item.filename.endswith("/data.pkl")), None)
            if entry is None or entry.file_size > 16 * 1024 * 1024:
                return None
            try:
                data = archive.read(entry)
            except (OSError, RuntimeError, ValueError, EOFError, KeyError, zipfile.BadZipFile, zlib.error, lzma.LZMAError):
                return None
    except (OSError, RuntimeError, ValueError, EOFError, zipfile.BadZipFile):
        if file.suffix.lower() not in _TORCH_SUFFIXES:
            return None
        try:
            with file.open("rb") as stream:
                data = stream.read(16 * 1024 * 1024)
        except OSError:
            return None
    if _checkpoint_pickle(data):
        return "checkpoints"
    return "upscale_models" if _upscale_pickle(data) else None


def infer_category(file):
    """Recognize common single-file layouts without loading tensors."""
    try:
        with file.open("rb") as stream:
            size = int.from_bytes(stream.read(8), "little")
            if not 0 < size <= 8 * 1024 * 1024:
                raise ValueError
            header = json.loads(stream.read(size))
    except (OSError, ValueError):
        return torch_category(file) if file.suffix.lower() in _TORCH_SUFFIXES else None
    if not isinstance(header, dict):
        return None
    keys = [key for key in header if key != "__metadata__"]
    def prefixes(*values):
        return any(key.startswith(values) for key in keys)
    if prefixes("lora_unet_", "lora_te_", "lora_transformer_") or any(
        ".lora_A." in key or ".lora_down." in key for key in keys
    ):
        return "loras"
    if prefixes("control_model.", "input_hint_block.", "controlnet_cond_embedding."):
        return "controlnet"
    if prefixes("model.diffusion_model."):
        return "checkpoints" if prefixes("first_stage_model.", "cond_stage_model.", "conditioner.") else "diffusion_models"
    if prefixes("first_stage_model.") and prefixes("cond_stage_model.", "conditioner."):
        return "checkpoints"
    if prefixes("double_blocks.", "joint_blocks.", "single_blocks."):
        return "diffusion_models"
    if prefixes("encoder.") and prefixes("decoder.") and prefixes("quant_conv.", "post_quant_conv."):
        return "vae"
    if _upscale_layout(keys):
        return "upscale_models"
    return None


def catalog_links(models, shared, aliases=()):
    export = (shared / "export").resolve()
    if export != shared / "export":
        return {}
    result = {}
    roots = {}
    for model in models:
        if not isinstance(model, dict) or model.get("status") != "ready" or model.get("source") not in {"hf", "ms"}:
            continue
        access = model.get("access_path", "")
        if not isinstance(access, str) or not access.startswith("/data/export/"):
            continue
        relative = Path(access).relative_to("/data/export")
        if ".." in relative.parts or len(relative.parts) < 3 or relative.parts[0] != model["source"]:
            continue
        root = (export / relative).resolve()
        if not root.is_relative_to(export / model["source"]) or not root.is_dir():
            continue
        roots[f"{relative.parts[0]}://{relative.parts[1]}/{relative.parts[2]}".lower()] = root
        for file in root.rglob("*"):
            if file.suffix.lower() not in WEIGHT_EXTENSIONS:
                continue
            resolved = file.resolve()
            if not resolved.is_relative_to(root) or not resolved.is_file():
                continue
            parts = file.relative_to(root).parts
            folders = [ALIASES.get(part, part) for part in parts[:-1]]
            category = next((folder for folder in reversed(folders) if folder in CATEGORIES), None)
            # Diffusers shards are not standalone native weights.
            if category is None and len(parts) == 1:
                try:
                    category = infer_category(resolved)
                except Exception:
                    logging.getLogger(__name__).debug("Cannot classify model file %s", resolved, exc_info=True)
                    category = None
            if category is None:
                continue
            name = relative.parts[:-1] if relative.name == "current" else relative.parts
            result[Path(category, *name, *parts)] = resolved
    for category, name, repo, file in aliases:
        if root := roots.get(repo.lower()):
            target = (root / file).resolve()
            available = diffusers_ready(target) if category == "diffusers" else target.is_file()
            if target.is_relative_to(root) and available:
                result.setdefault(Path(category, name), target)
    return result


def sync_links(projection, links):
    for path in projection.rglob("*"):
        if path.is_symlink() and path.relative_to(projection) not in links:
            path.unlink()
    for name, target in links.items():
        link = projection / name
        if not link.parent.resolve().is_relative_to(projection.resolve()):
            raise OSError("model path would traverse another projection")
        if link.is_symlink() and link.readlink() == target:
            continue
        link.parent.mkdir(parents=True, exist_ok=True)
        pending = link.with_name(link.name + ".tmp-link")
        pending.unlink(missing_ok=True)
        pending.symlink_to(target)
        pending.replace(link)


async def refresh(client, url, shared, projection, aliases=()):
    try:
        async with client.get(url + "/api/v1/models?status=ready", allow_redirects=False,
                              timeout=aiohttp.ClientTimeout(total=8)) as response:
            response.raise_for_status()
            models = await response.json()
        if not isinstance(models, list):
            raise ValueError("expected a Model Hub model list")
        await asyncio.to_thread(lambda: sync_links(projection, catalog_links(models, shared, aliases)))
        return True
    except (aiohttp.ClientError, OSError, RuntimeError, TimeoutError, ValueError):
        logging.warning("V-Scheduler model refresh failed; keeping the last model index")

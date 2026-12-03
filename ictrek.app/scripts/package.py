#!/usr/bin/env python3
from __future__ import annotations

import argparse
import io
import json
import os
import re
import shutil
import sys
import tarfile
import urllib.request
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
DIST = Path(os.getenv("COMFYUI_PACKAGE_DIR", str(Path.home() / "dev/build/ComfyUI/ictrek.app")))
SPREADSHEET = "Htotsn3oahO1zxt73YMcaB1zn8e"
REPOSITORY = "swr.cn-southwest-2.myhuaweicloud.com/ictrek/comfyui"
PROFILES = {
    "COMFYUI_AMD_WITHOUT_CUDA_IMAGE": ["AMD_with_mxn100"],
    "COMFYUI_AMD_IMAGE": ["AMD_with_cuda"],
    "COMFYUI_ARM_WITHOUT_CUDA_IMAGE": ["ARM_without_cuda"],
    "COMFYUI_ARM_IMAGE": ["ARM_with_cuda"],
    "COMFYUI_L4T_IMAGE": ["l4t"],
    "COMFYUI_THOR_SPARK_IMAGE": ["thor_spark"],
}
# Node profiles the Scheduler may deploy this same image to as a compute worker.
WORKER_IMAGES = {
    "amd-cuda": "COMFYUI_AMD_IMAGE",
    "amd-cpu": "COMFYUI_AMD_WITHOUT_CUDA_IMAGE",
    "arm-cuda": "COMFYUI_ARM_IMAGE",
    "arm-cpu": "COMFYUI_ARM_WITHOUT_CUDA_IMAGE",
    "jetson-orin": "COMFYUI_L4T_IMAGE",
    "jetson-thor": "COMFYUI_THOR_SPARK_IMAGE",
    "dgx-spark": "COMFYUI_THOR_SPARK_IMAGE",
}
def request(method: str, url: str, token: str = "", body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers, method=method), timeout=30) as response:
        value = json.load(response)
    if value.get("code") != 0:
        raise RuntimeError("Feishu request failed: " + url.split("?")[0])
    return value


def cell_text(value) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "".join(cell_text(part) for part in value).strip()
    if isinstance(value, dict):
        return str(value.get("text") or value.get("link") or "").strip()
    return "" if value is None else str(value).strip()


def column_name(index: int) -> str:
    output = ""
    while index:
        index, rem = divmod(index - 1, 26)
        output = chr(65 + rem) + output
    return output


class Feishu:
    def __init__(self) -> None:
        configured = os.getenv("FEISHU_CONFIG_FILE")
        paths = [Path(configured)] if configured else [Path.home() / ".feishu.components.json", Path.home() / ".feishu.json"]
        path = next((candidate for candidate in paths if candidate.is_file()), None)
        if path is None:
            raise RuntimeError("Feishu credential file not found")
        config = json.loads(path.read_text())
        login = request(
            "POST",
            "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
            body={"app_id": config["feishu_app_id"], "app_secret": config["feishu_app_secret"]},
        )
        self.token = login["tenant_access_token"]
        self.base = "https://open.feishu.cn/open-apis/sheets"
        response = request("GET", f"{self.base}/v3/spreadsheets/{SPREADSHEET}/sheets/query", self.token)
        self.sheets = {row["title"]: row["sheet_id"] for row in response["data"]["sheets"]}

    def release_image(self, title: str) -> str:
        sheet_id = self.sheets[title]
        response = request("GET", f"{self.base}/v2/spreadsheets/{SPREADSHEET}/values/{sheet_id}!A1:ZZ2", self.token)
        rows = response.get("data", {}).get("valueRange", {}).get("values", [])
        header = rows[0] if rows else []
        repos = rows[1] if len(rows) > 1 else []
        column = next((index for index, value in enumerate(header, 1) if cell_text(value) == "comfyui"), None)
        if column is None:
            raise RuntimeError(f"comfyui column missing from {title}")
        repository = cell_text(repos[column - 1]) if len(repos) >= column else ""
        if repository != REPOSITORY:
            raise RuntimeError(f"Unexpected comfyui repository in {title}")
        response = request(
            "GET",
            f"{self.base}/v2/spreadsheets/{SPREADSHEET}/values/{sheet_id}!{column_name(column)}4:{column_name(column)}2000",
            self.token,
        )
        values = response.get("data", {}).get("valueRange", {}).get("values", [])
        tag = next((cell_text(row[0]) for row in values if row and cell_text(row[0])), "")
        if not tag:
            raise RuntimeError(f"Published comfyui tag missing from {title}")
        return f"{repository or REPOSITORY}:{tag}"


def scheduler_release() -> str:
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.getenv("GH_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(
        "https://api.github.com/repos/ictrektech/V-Scheduler/releases/latest", headers=headers
    )
    with urllib.request.urlopen(req, timeout=30) as response:
        release = json.load(response)
    tag = release.get("tag_name", "")
    if release.get("draft") or release.get("prerelease") or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise RuntimeError("No verified stable V-Scheduler release")
    sys.stdout.write(f"V-Scheduler latest published dependency: {tag}\n")
    return f">={tag[1:]}"


def render(version: str, images: dict[str, str], stage: Path, scheduler: str) -> None:
    images = {**images, "V_SCHEDULER_BACKEND_IMAGES": json.dumps(
        {profile: images[variable] for profile, variable in WORKER_IMAGES.items()}, separators=(",", ":"))}
    stage.mkdir(parents=True)
    for name in ("manifest.yml", "configs.yml", "routers.yml", "README.zh-CN.md", "README.en.md"):
        text = (SRC / name).read_text(encoding="utf-8").replace("__APP_VERSION__", version)
        if name == "manifest.yml":
            manifest = yaml.safe_load(text.replace("__V_SCHEDULER_DEPENDENCY__", json.dumps(scheduler)))
            text = yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False)
        (stage / name).write_text(text, encoding="utf-8")
    shutil.copy2(SRC / "icon.png", stage / "icon.png")
    env = "".join(f"{key}={value}\n" for key, value in images.items())
    (stage / ".env").write_text(env, encoding="utf-8")
    compose = (SRC / "docker-compose.yml").read_text(encoding="utf-8").replace("__APP_VERSION__", version)
    compose = re.sub(
        r"\$\{([A-Z0-9_]+)(?::-[^}]*)?\}",
        lambda match: images.get(match.group(1), match.group(0)),
        compose,
    )
    (stage / "docker-compose.yml").write_text(compose, encoding="utf-8")
    if re.search(r"\$\{[^}]*_IMAGE[^}]*\}", compose):
        raise RuntimeError("unrendered image variable remains")


def package(version: str, stage: Path) -> Path:
    DIST.mkdir(parents=True, exist_ok=True)
    app_tar = DIST / "app.tar.gz"
    members = [".env", "manifest.yml", "docker-compose.yml", "configs.yml", "routers.yml", "icon.png", "README.zh-CN.md", "README.en.md"]
    with tarfile.open(app_tar, "w:gz") as archive:
        for name in members:
            archive.add(stage / name, arcname=name)
    output = DIST / f"comfyui_{version}_pull.tar"
    payload = app_tar.read_bytes()
    info = tarfile.TarInfo("app.tar.gz")
    info.size = len(payload)
    with tarfile.open(output, "w") as archive:
        archive.addfile(info, io.BytesIO(payload))
    with tarfile.open(output) as archive:
        if archive.getnames() != ["app.tar.gz"]:
            raise RuntimeError("invalid outer package")
    for name in members:
        if name == "icon.png":
            continue
        text = (stage / name).read_text()
        if re.search(r"__[A-Z0-9_]+__", text):
            raise RuntimeError(f"unrendered placeholder: {name}")
    compose = yaml.safe_load((stage / "docker-compose.yml").read_text())
    if not compose.get("networks", {}).get("vos_default", {}).get("external"):
        raise RuntimeError("missing external vos_default network")
    expected_profiles = {"amd-cpu", "amd-cuda", "arm-cpu", "arm-cuda", "jetson-orin", "jetson-thor", "dgx-spark"}
    manifest = yaml.safe_load((stage / "manifest.yml").read_text())
    if manifest.get("require-profiles") is not True or {p["name"] for p in manifest["profiles"]} != expected_profiles:
        raise RuntimeError("mismatched manifest profiles")
    for profile in manifest["profiles"]:
        for field in ("title", "description"):
            localized = profile.get(field)
            if not isinstance(localized, dict) or not all(
                isinstance(localized.get(language), str) and localized[language].strip()
                for language in ("zh-CN", "en")
            ):
                raise RuntimeError(f"{profile['name']} must provide a Chinese and English {field}")
        if set(profile.get("conflicts", [])) != expected_profiles - {profile["name"]}:
            raise RuntimeError("profile conflicts must enforce single selection")
    selected_profiles = [profile for service in compose["services"].values() for profile in service["profiles"]]
    if sorted(selected_profiles) != sorted(expected_profiles):
        raise RuntimeError("mismatched Compose profiles")
    for service in compose["services"].values():
        expected_runtimes = {None if profile.endswith("-cpu") else "nvidia" for profile in service["profiles"]}
        if expected_runtimes != {service.get("runtime")}:
            raise RuntimeError("wrong runtime for profile")
        if not re.match(r"^[\w.-]+\.[\w.-]+(?::\d+)?/[^\s]+$", service.get("image", "")):
            raise RuntimeError("invalid service image")
        if not service.get("networks", {}).get("vos_default", {}).get("aliases"):
            raise RuntimeError("missing vos_default service alias")
    routing = yaml.safe_load((stage / "routers.yml").read_text())
    routers = routing["routers"]
    expected = {"comfyui": "/app/com.ictrek.comfyui/", "comfyui-guide": "/app/com.ictrek.comfyui/guide"}
    if routing.get("router-type") != "structured" or len(routers) != 2 or {r.get("id") for r in routers} != set(expected):
        raise RuntimeError("expected two peer ComfyUI pages, with no nested groups")
    for route in routers:
        if route.get("kind") != "page" or "children" in route or route.get("iframe-src") != expected[route["id"]] or not route.get("embed"):
            raise RuntimeError("invalid ComfyUI page route")
        if bool(route.get("entry-point")) != (route["id"] == "comfyui"):
            raise RuntimeError("only the workflow editor may be the app entry point")
    if manifest["version"] != version:
        raise RuntimeError("manifest version mismatch")
    with tarfile.open(app_tar) as inner:
        if set(inner.getnames()) != set(members):
            raise RuntimeError("invalid inner package")
    return output


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default=os.getenv("PACKAGE_VERSION", ""))
    args = parser.parse_args()
    version = args.version or (ROOT / "VERSION").read_text().strip()
    from vos_version import UPSTREAM_VERSION, split_version

    if split_version(version)[0] != UPSTREAM_VERSION:
        raise SystemExit(f"VOS version must follow upstream {UPSTREAM_VERSION}")
    sys.stdout.write(f"[INFO] Package version: {version}\n[INFO] Image source: pull\n")
    feishu = Feishu()
    images = {}
    for variable, sheets in PROFILES.items():
        errors = []
        for sheet in sheets:
            try:
                images[variable] = feishu.release_image(sheet)
            except Exception as exc:
                errors.append(str(exc))
                continue
            profile = variable.removeprefix("COMFYUI_").removesuffix("_IMAGE").lower().replace("_", "-")
            sys.stdout.write(f"[INFO] {profile} ({sheet}) comfyui -> {images[variable]}\n")
            break
        if variable not in images:
            raise RuntimeError("; ".join(errors))
    stage = DIST / "staging"
    if stage.exists():
        shutil.rmtree(stage)
    render(version, images, stage, scheduler_release())
    output = package(version, stage)
    sys.stdout.write(f"{output}\n")


if __name__ == "__main__":
    main()

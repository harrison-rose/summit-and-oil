"""Talk to ComfyUI running on this PC (http://127.0.0.1:8188). Free, local, no account.

Starts ComfyUI if it isn't running (and stops it again afterwards), queues a workflow from
workflows/, waits for it, and returns the images.
"""
from __future__ import annotations

import io
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

from PIL import Image

from . import ROOT

WORKFLOWS = ROOT / "workflows"


class ComfyError(RuntimeError):
    pass


def _get(url: str, timeout: float = 10) -> bytes:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def is_up(cfg: dict) -> bool:
    try:
        _get(cfg["comfyui"]["url"] + "/system_stats", timeout=3)
        return True
    except (urllib.error.URLError, OSError):
        return False


class ComfyUI:
    """Context manager: `with ComfyUI(cfg) as comfy: images = comfy.run(workflow)`."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.url = cfg["comfyui"]["url"]
        self.proc: subprocess.Popen | None = None
        self.log = None

    def __enter__(self) -> "ComfyUI":
        if not is_up(self.cfg):
            self.start()
        return self

    def __exit__(self, *exc) -> None:
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.log:
            self.log.close()

    def start(self) -> None:
        base = Path(self.cfg["comfyui"]["dir"])
        python = base / "python_embeded" / "python.exe"
        main = base / "ComfyUI" / "main.py"
        if not python.exists() or not main.exists():
            raise ComfyError(f"ComfyUI not found in {base} (check [comfyui] dir in config.toml)")
        port = urllib.parse.urlparse(self.url).port or 8188
        log_path = ROOT / "designs" / "_comfyui.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log = open(log_path, "w", encoding="utf-8", errors="replace")
        print(f"Starting ComfyUI (log: {log_path.relative_to(ROOT)}) ...")
        self.proc = subprocess.Popen(
            [str(python), "-s", str(main), "--windows-standalone-build", "--disable-auto-launch",
             "--listen", "127.0.0.1", "--port", str(port)],
            cwd=str(base), stdout=self.log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        deadline = time.time() + self.cfg["comfyui"]["start_timeout_s"]
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise ComfyError(f"ComfyUI stopped while starting: see {log_path}")
            if is_up(self.cfg):
                return
            time.sleep(2)
        raise ComfyError(f"ComfyUI did not start within {self.cfg['comfyui']['start_timeout_s']} s: see {log_path}")

    def upload_image(self, path: Path, name: str | None = None) -> str:
        """Copy an image into ComfyUI's input folder (for LoadImage). Returns the name to use."""
        boundary = uuid.uuid4().hex
        name = name or path.name
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n"
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\n"
                f"Content-Type: application/octet-stream\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
        req = urllib.request.Request(self.url + "/upload/image", data=body,
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())["name"]
        except urllib.error.HTTPError as e:
            raise ComfyError(f"ComfyUI refused the photo upload: {e.read().decode(errors='replace')[:300]}") from e

    def run(self, workflow: dict, timeout: float = 600) -> list[Image.Image]:
        """Queue a workflow (API format) and return its output images."""
        body = json.dumps({"prompt": workflow, "client_id": uuid.uuid4().hex}).encode()
        req = urllib.request.Request(self.url + "/prompt", data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                prompt_id = json.loads(r.read())["prompt_id"]
        except urllib.error.HTTPError as e:
            raise ComfyError(f"ComfyUI rejected the workflow: {e.read().decode(errors='replace')[:800]}") from e
        deadline = time.time() + timeout
        while time.time() < deadline:
            history = json.loads(_get(f"{self.url}/history/{prompt_id}"))
            if prompt_id in history:
                entry = history[prompt_id]
                status = entry.get("status", {})
                if status.get("status_str") == "error":
                    raise ComfyError(f"ComfyUI error: {json.dumps(status.get('messages', ''))[:800]}")
                images = []
                for out in entry.get("outputs", {}).values():
                    for im in out.get("images", []):
                        q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""),
                                                    "type": im.get("type", "output")})
                        images.append(Image.open(io.BytesIO(_get(f"{self.url}/view?{q}", timeout=60))).convert("RGB"))
                return images
            time.sleep(1)
        raise ComfyError(f"ComfyUI took longer than {timeout} s")


def load_workflow(name: str, values: dict) -> dict:
    """Load workflows/<name>.json and fill in its "{{placeholders}}"."""
    raw = json.loads((WORKFLOWS / f"{name}.json").read_text(encoding="utf-8"))

    def fill(node):
        if isinstance(node, dict):
            return {k: fill(v) for k, v in node.items() if not k.startswith("_")}
        if isinstance(node, list):
            return [fill(v) for v in node]
        if isinstance(node, str) and node.startswith("{{") and node.endswith("}}"):
            key = node[2:-2]
            if key not in values:
                raise ComfyError(f"workflow {name}: no value for {node}")
            return values[key]
        return node

    return fill(raw)

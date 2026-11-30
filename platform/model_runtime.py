"""Manage one local llama.cpp process with the verified energy adapter active."""
import json
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import Request, urlopen

from prepare_adapter import ROOT, VAR, prepare

PRICE_SCHEMA = {
    "type": "object", "properties": {"price": {"type": "number"}},
    "required": ["price"], "additionalProperties": False,
}


class EnergyModel:
    def __init__(self, device):
        self.device = device
        self.phase = "starting"
        self.detail = ""
        self.process = None
        self.manifest = None
        self.port = None
        self.api_key = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self.start, daemon=True)
        self.thread.start()

    def request(self, path, body=None, timeout=120):
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        request = Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                          headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"})
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)

    def start(self):
        api_file = None
        try:
            self.manifest = prepare()
            with socket.socket() as listener:
                listener.bind(("127.0.0.1", 0))
                self.port = listener.getsockname()[1]
            with NamedTemporaryFile(dir=VAR, prefix=".model-key-", mode="w", encoding="ascii", delete=False) as secret:
                secret.write(self.api_key + "\n")
                api_file = Path(secret.name)
            command = [
                str(ROOT / "runtime" / "llama" / "llama-server.exe"),
                "--model", str(ROOT / "models" / "Qwen3.5-9B-Q4_K_M.gguf"),
                "--lora", str(VAR / self.manifest["adapter_file"]), "--alias", "energy-research",
                "--host", "127.0.0.1", "--port", str(self.port), "--device", self.device,
                "--api-key-file", str(api_file),
                "--ctx-size", "4096", "--parallel", "1", "--fit", "on", "--fit-target", "700",
                "--batch-size", "256", "--ubatch-size", "128", "--reasoning", "off",
            ]
            with (VAR / "model.log").open("wb") as log:
                self.process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT,
                                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            end = time.monotonic() + 240
            while time.monotonic() < end:
                if self.process.poll() is not None:
                    raise RuntimeError("推理进程已退出，请查看 model.log。")
                try:
                    if self.request("/health", timeout=2).get("status") == "ok":
                        adapters = self.request("/lora-adapters", timeout=5)
                        if not any(item.get("scale") == 1 and Path(item.get("path", "")).name == self.manifest["adapter_file"]
                                   for item in adapters):
                            raise RuntimeError("推理服务未启用指定的 LoRA 适配器。")
                        self.phase = "ready"
                        return
                except (URLError, TimeoutError):
                    pass
                time.sleep(1)
            raise TimeoutError("本地模型加载超时。")
        except Exception as exc:
            self.phase = "failed"
            self.detail = str(exc)
            self.close()
        finally:
            if api_file is not None:
                api_file.unlink(missing_ok=True)

    def status(self):
        if self.phase == "ready" and self.process.poll() is not None:
            self.phase, self.detail = "failed", "推理服务已停止，请重启平台。"
        return {"state": self.phase, "detail": self.detail, "busy": self.lock.locked(),
                "model": self.manifest}

    def chat(self, messages, *, max_tokens, price=False, schema=None):
        if self.status()["state"] != "ready":
            raise RuntimeError(self.detail or "模型正在加载，请稍候。")
        body = {"model": "energy-research", "messages": messages, "max_tokens": max_tokens,
                "temperature": 0, "stream": False, "chat_template_kwargs": {"enable_thinking": False}}
        if price or schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"schema": PRICE_SCHEMA if price else schema}}
        with self.lock:
            result = self.request("/v1/chat/completions", body)
        content = result["choices"][0]["message"].get("content")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("模型未返回可读结果。")
        return content.strip()

    def count_context(self, messages):
        # Allow for the chat template's role markers and generation prefix.
        text = "\n\n".join(message["content"] for message in messages)
        count = self.request("/tokenize", {"content": text, "add_special": False}, timeout=15)
        return len(count["tokens"]) + 18 * len(messages) + 48

    def close(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(8)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()

"""Optional fine-tuned model backends (GGUF via llama-cpp-python, or transformers). Imports are lazy."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Protocol

log = logging.getLogger("scorer.backends")


class ModelBackend(Protocol):
    name: str

    def generate(self, messages: list[dict[str, str]]) -> str: ...


class LlamaCppBackend:
    def __init__(self, path: str, name: str) -> None:
        from llama_cpp import Llama  # lazy: heavy optional dependency

        self.name = name
        self._llm = Llama(model_path=path, n_ctx=int(os.getenv("SCORER_N_CTX", "4096")), verbose=False)

    def generate(self, messages: list[dict[str, str]]) -> str:
        out = self._llm.create_chat_completion(messages=messages, temperature=0.0, max_tokens=256)
        return str(out["choices"][0]["message"]["content"])


class TransformersBackend:
    def __init__(self, path: str, name: str) -> None:
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        self.name = name
        self._torch = torch
        if (Path(path) / "adapter_config.json").exists():
            from peft import AutoPeftModelForCausalLM

            self._model = AutoPeftModelForCausalLM.from_pretrained(path)
        else:
            self._model = AutoModelForCausalLM.from_pretrained(path)
        self._tok = AutoTokenizer.from_pretrained(path)

    def generate(self, messages: list[dict[str, str]]) -> str:
        prompt = self._tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        inputs = self._tok(prompt, return_tensors="pt")
        with self._torch.no_grad():
            out = self._model.generate(**inputs, max_new_tokens=256, do_sample=False)
        return str(self._tok.decode(out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True))


def load_model_backend(path: str, name: str | None = None) -> ModelBackend:
    """Load a GGUF (llama-cpp) or HF/PEFT directory model. Raises if the runtime or files are unavailable."""
    label = name or f"scorer-model:{Path(path).stem}"
    if path.lower().endswith(".gguf"):
        return LlamaCppBackend(path, label)
    return TransformersBackend(path, label)

"""M10t: QLoRA fine-tuning script (script twin of notebooks/train_lora.ipynb; same config).

Needs a CUDA GPU with ``trl peft datasets bitsandbytes`` (Colab T4 / Kaggle). Without them it only writes the
config and exits, so importing ``TrainConfig`` (as the notebooks do) is always safe.

    python -m jobs.finetune.train_lora --data jobs/finetune/data/train.jsonl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import cast

DEFAULT_DATA = Path(__file__).resolve().parent / "data" / "train.jsonl"
CONFIG_PATH = Path(__file__).resolve().parent / "train_config.json"


@dataclass
class TrainConfig:
    base_model: str = "Qwen/Qwen2.5-1.5B-Instruct"
    lora_r: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    learning_rate: float = 2e-4
    num_train_epochs: int = 3
    per_device_train_batch_size: int = 4
    gradient_accumulation_steps: int = 4
    warmup_ratio: float = 0.05
    max_seq_length: int = 2048
    quantization: str = "4bit-qlora"
    seed: int = 3407
    output_dir: str = "outputs/scorer-lora"


def load_labelled_rows(path: Path) -> list[dict[str, object]]:
    rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    return [r for r in rows if r.get("label") and r["messages"][-1]["role"] == "assistant"]  # type: ignore[index]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--epochs", type=int, default=None)
    args = ap.parse_args(argv)

    cfg = TrainConfig()
    if args.epochs:
        cfg.num_train_epochs = args.epochs
    CONFIG_PATH.write_text(json.dumps(asdict(cfg), indent=2) + "\n", encoding="utf-8", newline="\n")

    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig
        from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        from trl import SFTConfig, SFTTrainer
    except ImportError as exc:
        print(f"GPU training dependencies not installed locally ({exc}). Use notebooks/train_lora.ipynb.")
        return 0
    if not torch.cuda.is_available():
        print("No CUDA GPU available; run on Colab/Kaggle (notebooks/train_lora.ipynb).")
        return 0

    rows = load_labelled_rows(args.data)
    if not rows:
        print(
            f"{args.data} has no labelled rows; run jobs/finetune/build_dataset.py with GROQ_API_KEY first."
        )
        return 2
    tokenizer = AutoTokenizer.from_pretrained(cfg.base_model)
    dataset = Dataset.from_list(
        [
            {
                "text": tokenizer.apply_chat_template(
                    cast(list[dict[str, str]], r["messages"]),
                    tokenize=False,
                    add_generation_prompt=False,
                )
            }
            for r in rows
        ]
    )
    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.float16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(cfg.base_model, quantization_config=bnb, device_map="auto")
    peft_config = LoraConfig(
        r=cfg.lora_r,
        lora_alpha=cfg.lora_alpha,
        lora_dropout=cfg.lora_dropout,
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    trainer = SFTTrainer(
        model=model,
        train_dataset=dataset,
        peft_config=peft_config,
        processing_class=tokenizer,
        args=SFTConfig(
            output_dir=cfg.output_dir,
            dataset_text_field="text",
            max_seq_length=cfg.max_seq_length,
            learning_rate=cfg.learning_rate,
            num_train_epochs=cfg.num_train_epochs,
            per_device_train_batch_size=cfg.per_device_train_batch_size,
            gradient_accumulation_steps=cfg.gradient_accumulation_steps,
            warmup_ratio=cfg.warmup_ratio,
            lr_scheduler_type="cosine",
            seed=cfg.seed,
            logging_steps=5,
            fp16=True,
            report_to="none",
        ),
    )
    t0 = time.time()
    stats = trainer.train()
    trainer.save_model(cfg.output_dir + "/adapter")
    Path("train_run.json").write_text(
        json.dumps(
            {
                "hyperparameters": asdict(cfg),
                "train_rows_used": len(rows),
                "train_data_sha256": hashlib.sha256(args.data.read_bytes()).hexdigest(),
                "train_seconds": round(time.time() - t0, 1),
                "final_train_loss": stats.training_loss,
                "log_history": trainer.state.log_history,
                "gpu": torch.cuda.get_device_name(0),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print("saved adapter to", cfg.output_dir + "/adapter", "and train_run.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

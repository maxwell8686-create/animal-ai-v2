from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8:replace")

from ultralytics import YOLO

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except AttributeError:
    pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Train a YOLO classification model on prepared species dataset")
    parser.add_argument("--data", type=Path, default=Path("data/species_classification"), help="Path to classification dataset root")
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--model", type=str, default="yolov8n-cls.pt", help="Base classification model to fine-tune")
    parser.add_argument("--output", type=Path, default=Path("models/species_yolov8n-cls.pt"), help="Output model path")
    args = parser.parse_args()

    model = YOLO(args.model)
    data_path = args.data
    if data_path.is_file():
        data_path = data_path.parent
    model.train(
        data=str(data_path),
        epochs=args.epochs,
        batch=args.batch,
        imgsz=args.imgsz,
        task="classify",
        project="runs",
        name="classify/species_finetune",
        exist_ok=True,
    )

    best_model = Path("runs") / "classify" / "species_finetune" / "weights" / "best.pt"
    if not best_model.exists():
        candidates = list(Path("runs").rglob("best.pt"))
        best_model = next((p for p in candidates if "species_finetune" in str(p)), best_model)
    if best_model.exists():
        args.output.parent.mkdir(parents=True, exist_ok=True)
        best_model.replace(args.output)
        print(f"Saved fine-tuned model to {args.output}")
    else:
        raise FileNotFoundError(f"Expected trained model at {best_model}")


if __name__ == "__main__":
    main()


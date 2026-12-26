"""Species-level learning from human-confirmed crop examples."""

from __future__ import annotations

import os
import random
import shutil
import sqlite3
from pathlib import Path

import cv2
import numpy as np
import torch
import yaml
from ultralytics import YOLO

from animal_ai.config import AppConfig
from animal_ai.storage.schema import migrate

VALID_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
DEFAULT_SPECIES_DATASET = Path("data/species_classification_v2")


def count_known_species_images(root: Path) -> dict[str, int]:
    if not root.exists():
        return {}
    counts: dict[str, int] = {}
    for species_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        if species_dir.name.startswith("_"):
            continue
        count = sum(
            1
            for path in species_dir.iterdir()
            if path.is_file() and path.suffix.lower() in VALID_IMAGE_EXTENSIONS
        )
        if count:
            counts[species_dir.name] = count
    return counts


def learning_readiness(
    config: AppConfig,
    min_images: int = 2,
    exclude_species: tuple[str, ...] = ("Unknown Bird", "Unknown Animal"),
) -> dict[str, object]:
    excluded = {species.lower() for species in exclude_species}
    counts = {
        species: count
        for species, count in count_known_species_images(config.paths.known_species_root).items()
        if species.lower() not in excluded
    }
    ready = {species: count for species, count in counts.items() if count >= min_images}
    needs_more = {
        species: {"count": count, "needed": min_images - count}
        for species, count in counts.items()
        if 0 < count < min_images
    }
    model_path = config.root / "models" / "species_yolov8n-cls.pt"
    dataset_path = config.root / DEFAULT_SPECIES_DATASET / "data.yaml"
    return {
        "min_images": min_images,
        "species": counts,
        "ready_species": ready,
        "needs_more": needs_more,
        "ready_species_count": len(ready),
        "total_examples": sum(counts.values()),
        "can_train": len(ready) >= 2,
        "model_exists": model_path.exists(),
        "model_path": str(model_path),
        "dataset_exists": dataset_path.exists(),
        "dataset_path": str(dataset_path.parent),
    }


def resolve_ultralytics_device(device: str) -> str:
    if device == "auto":
        return "0" if torch.cuda.is_available() else "cpu"
    if device == "cuda":
        return "0"
    return device


def sanitize_species_name(species_name: str) -> str:
    return species_name.replace("/", "_").replace("\\", "_").strip()


def dataset_class_folder(species_name: str) -> str:
    return sanitize_species_name(species_name).replace(" ", "_")


def export_confirmed_examples(config: AppConfig) -> dict[str, int]:
    connection = sqlite3.connect(config.paths.database, timeout=30.0)
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.row_factory = sqlite3.Row
    migrate(connection)
    rows = connection.execute(
        """
        SELECT d.id, d.crop_path, s.common_name AS species_name
        FROM detections d
        JOIN species s ON s.id=d.species_id
        WHERE d.review_status='accepted' AND d.crop_path IS NOT NULL
        ORDER BY s.common_name, d.id
        """
    ).fetchall()

    exported: dict[str, int] = {}
    for row in rows:
        crop_path = Path(row["crop_path"])
        if not crop_path.is_file():
            continue
        species_name = sanitize_species_name(row["species_name"])
        destination_dir = config.paths.known_species_root / species_name
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination_path = destination_dir / f"reviewed_{int(row['id'])}_{crop_path.name}"
        if destination_path.exists():
            continue
        shutil.copy2(crop_path, destination_path)
        exported[species_name] = exported.get(species_name, 0) + 1

    connection.close()
    return exported


def find_species_images(root: Path) -> dict[str, list[Path]]:
    species_images: dict[str, list[Path]] = {}
    if not root.exists():
        raise FileNotFoundError(f"known_species root not found: {root}")
    for species_dir in sorted(path for path in root.iterdir() if path.is_dir()):
        species_name = species_dir.name.strip()
        if not species_name or species_name.startswith("_"):
            continue
        images = [
            path
            for path in species_dir.iterdir()
            if path.is_file() and path.suffix.lower() in VALID_IMAGE_EXTENSIONS
        ]
        if images:
            species_images[species_name] = sorted(images)
    return species_images


def split_images(
    images: list[Path],
    train_ratio: float,
    val_ratio: float,
) -> tuple[list[Path], list[Path], list[Path]]:
    shuffled = images[:]
    random.shuffle(shuffled)
    count = len(shuffled)
    if count == 1:
        return shuffled, [], []
    if count == 2:
        return shuffled[:1], shuffled[1:], []

    train_count = max(1, int(count * train_ratio))
    val_count = int(count * val_ratio)
    if train_count + val_count >= count:
        val_count = 1
        train_count = max(1, count - 1)

    train = shuffled[:train_count]
    val = shuffled[train_count : train_count + val_count]
    test = shuffled[train_count + val_count :]
    if not val and count > 1 and train:
        val = [train.pop()]
    if not test and count > 2 and train:
        test = [train.pop()]
    return train, val, test


def _simple_augment_and_save(src: Path, dst: Path) -> None:
    image = cv2.imread(str(src))
    if image is None or image.size == 0:
        return
    # Random horizontal flip
    if random.random() < 0.5:
        image = cv2.flip(image, 1)
    # Random brightness/contrast via HSV scaling
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV).astype(np.float32)
    v_scale = random.uniform(0.8, 1.2)
    hsv[:, :, 2] = np.clip(hsv[:, :, 2] * v_scale, 0, 255)
    image = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2BGR)
    # Small random rotation
    angle = random.uniform(-12.0, 12.0)
    h, w = image.shape[:2]
    M = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    image = cv2.warpAffine(image, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    cv2.imwrite(str(dst), image)


def prepare_species_dataset(
    source_root: Path,
    output_root: Path,
    train_ratio: float = 0.8,
    val_ratio: float = 0.1,
    min_images: int = 2,
    seed: int = 42,
    exclude_species: tuple[str, ...] = ("Unknown Bird", "Unknown Animal"),
    *,
    balance: bool = False,
    augment: bool = False,
    augment_count: int = 0,
) -> dict[str, int]:
    random.seed(seed)
    all_species_images = find_species_images(source_root)
    excluded = {species.lower() for species in exclude_species}
    species_images = {
        species: images
        for species, images in all_species_images.items()
        if len(images) >= min_images and species.lower() not in excluded
    }
    if not species_images:
        raise ValueError(f"No species have at least {min_images} image(s) in {source_root}")

    output_root = output_root.resolve()
    for subset in ("train", "val", "test"):
        subset_root = output_root / subset
        if subset_root.exists():
            shutil.rmtree(subset_root)
        subset_root.mkdir(parents=True, exist_ok=True)

    summary: dict[str, int] = {}
    class_names: list[str] = []
    for species, images in species_images.items():
        train, val, test = split_images(images, train_ratio, val_ratio)
        class_names.append(species)
        for subset, subset_images in (("train", train), ("val", val), ("test", test)):
            destination = output_root / subset / dataset_class_folder(species)
            destination.mkdir(parents=True, exist_ok=True)
            for image in subset_images:
                shutil.copy2(image, destination / image.name)
        summary[species] = len(images)

    names_text = "\n".join(f"  {index}: {name}" for index, name in enumerate(class_names))
    (output_root / "data.yaml").write_text(
        f"""path: {output_root.as_posix()}
train: {(output_root / "train").as_posix()}
val: {(output_root / "val").as_posix()}
test: {(output_root / "test").as_posix()}
names:
{names_text}
""",
        encoding="utf-8",
    )
    return summary


def train_species_model(
    dataset_root: Path,
    base_model: Path | str,
    output_model: Path,
    epochs: int = 20,
    batch: int = 16,
    image_size: int = 224,
    device: str = "cpu",
    augment: bool = False,
) -> Path:
    # Decide training device based on PyTorch CUDA availability.
    cuda_available = torch.cuda.is_available()
    selected_device = "0" if cuda_available else "cpu"
    # Print clear startup information
    print("CUDA available:" , cuda_available)
    if cuda_available:
        try:
            gpu_name = torch.cuda.get_device_name(0)
        except Exception:
            gpu_name = "<unknown GPU>"
        print("GPU name:", gpu_name)
    print("Selected training device:", selected_device)

    # Enable AMP if using CUDA
    amp_flag = bool(cuda_available)

    # Choose sensible workers for Windows (and general use)
    try:
        cpu_count = os.cpu_count() or 1
    except Exception:
        cpu_count = 1
    workers = min(4, max(0, cpu_count - 1))

    model = YOLO(str(base_model))
    # Check dataset structure to avoid common YOLO warnings when labels are missing
    data_yaml = Path(dataset_root) / "data.yaml"
    if data_yaml.exists():
        try:
            raw = yaml.safe_load(data_yaml.read_text(encoding="utf-8")) or {}
            names = raw.get("names", [])
            if not names:
                print("Warning: dataset data.yaml has no 'names' defined")
        except Exception:
            print("Warning: could not parse data.yaml for dataset checks")
    else:
        print(f"Warning: dataset data.yaml not found at {data_yaml}; YOLO may treat this as a detection dataset")

    model.train(
        data=str(dataset_root),
        epochs=epochs,
        batch=batch,
        imgsz=image_size,
        task="classify",
        project="runs",
        name="classify/species_finetune",
        exist_ok=True,
        device=selected_device,
        augment=augment,
        amp=amp_flag,
        workers=workers,
    )

    best_model = Path("runs") / "classify" / "species_finetune" / "weights" / "best.pt"
    if not best_model.exists():
        candidates = sorted(Path("runs").rglob("best.pt"), key=lambda path: path.stat().st_mtime)
        best_model = candidates[-1] if candidates else best_model
    if not best_model.exists():
        raise FileNotFoundError(f"Expected trained model at {best_model}")
    output_model.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best_model, output_model)
    return output_model


def resolve_species_id(connection: sqlite3.Connection, species_name: str) -> int:
    row = connection.execute(
        "SELECT id FROM species WHERE common_name=?",
        (species_name,),
    ).fetchone()
    if row:
        return int(row[0])
    cursor = connection.execute(
        "INSERT INTO species(common_name, animal_group) VALUES (?, ?)",
        (species_name, "bird"),
    )
    return int(cursor.lastrowid)


def load_class_names(model: YOLO, dataset_root: Path) -> dict[int, str]:
    names = model.names if isinstance(model.names, dict) else dict(enumerate(model.names))
    data_yaml = dataset_root / "data.yaml"
    if data_yaml.exists():
        raw = yaml.safe_load(data_yaml.read_text(encoding="utf-8")) or {}
        yaml_names = raw.get("names", []) or []
        if isinstance(yaml_names, dict) and len(yaml_names) == len(names):
            return {int(index): str(name) for index, name in yaml_names.items()}
        if isinstance(yaml_names, list) and len(yaml_names) == len(names):
            return {index: str(name) for index, name in enumerate(yaml_names)}
    return {int(index): str(name).replace("_", " ") for index, name in names.items()}


def species_prediction_decision(
    confidences: list[float],
    min_confidence: float = 0.65,
    min_margin: float = 0.15,
) -> tuple[int | None, float, float]:
    """Return the accepted class index, top confidence, and top-vs-runner-up margin.

    A prediction must clear both the absolute confidence threshold and the margin from
    the second-best class. The margin check keeps visually similar species in the
    review queue instead of adding brittle automatic labels.
    """
    if not confidences:
        return None, 0.0, 0.0
    ranked = sorted(enumerate(confidences), key=lambda item: item[1], reverse=True)
    top_index, top_confidence = ranked[0]
    runner_up_confidence = ranked[1][1] if len(ranked) > 1 else 0.0
    margin = float(top_confidence - runner_up_confidence)
    if float(top_confidence) < min_confidence or margin < min_margin:
        return None, float(top_confidence), margin
    return int(top_index), float(top_confidence), margin


def classify_bird_detections(
    config: AppConfig,
    model_path: Path,
    dataset_root: Path,
    min_confidence: float = 0.65,
    min_margin: float = 0.15,
    overwrite: bool = False,
    device: str = "cpu",
) -> tuple[int, int, int]:
    connection = sqlite3.connect(config.paths.database, timeout=30.0)
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.row_factory = sqlite3.Row
    migrate(connection)

    device = resolve_ultralytics_device(device)
    model = YOLO(str(model_path))
    class_names = load_class_names(model, dataset_root)
    unknown_species_id = resolve_species_id(connection, "Unknown Bird")

    sql = """
        SELECT id, crop_path
        FROM detections
        WHERE detected_label='bird'
          AND crop_path IS NOT NULL
          AND review_status!='accepted'
    """
    if not overwrite:
        sql += " AND species_id IS NULL"
    rows = connection.execute(sql + " ORDER BY id").fetchall()

    processed = 0
    assigned = 0
    unknown = 0
    for row in rows:
        crop_path = Path(row["crop_path"])
        if not crop_path.is_file():
            continue
        results = model.predict(source=str(crop_path), device=device, verbose=False)
        if not results or results[0].probs is None:
            continue
        probs = results[0].probs
        confidences = [float(value) for value in probs.data.detach().cpu().tolist()]
        top_index, _confidence, _margin = species_prediction_decision(
            confidences,
            min_confidence=min_confidence,
            min_margin=min_margin,
        )
        if top_index is not None:
            species_id = resolve_species_id(connection, class_names[top_index])
            assigned += 1
        else:
            species_id = unknown_species_id
            unknown += 1
        connection.execute(
            "UPDATE detections SET species_id=? WHERE id=?",
            (species_id, int(row["id"])),
        )
        processed += 1
        if processed % 100 == 0:
            connection.commit()

    connection.commit()
    connection.close()
    return processed, assigned, unknown


def run_learning_pipeline(
    config: AppConfig,
    dataset_root: Path,
    output_model: Path,
    base_model: Path | str,
    epochs: int,
    batch: int,
    image_size: int,
    min_confidence: float,
    min_margin: float,
    device: str,
    overwrite: bool,
) -> dict[str, object]:
    exported = export_confirmed_examples(config)
    dataset_summary = prepare_species_dataset(config.paths.known_species_root, dataset_root)
    trained_model = train_species_model(
        dataset_root,
        base_model,
        output_model,
        epochs=epochs,
        batch=batch,
        image_size=image_size,
        device=device,
    )
    processed, assigned, unknown = classify_bird_detections(
        config,
        trained_model,
        dataset_root,
        min_confidence=min_confidence,
        min_margin=min_margin,
        overwrite=overwrite,
        device=device,
    )
    return {
        "exported": exported,
        "dataset": dataset_summary,
        "model": str(trained_model),
        "processed": processed,
        "assigned": assigned,
        "unknown": unknown,
    }


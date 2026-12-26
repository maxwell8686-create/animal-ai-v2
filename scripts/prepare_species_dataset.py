from __future__ import annotations

import argparse
import random
import shutil
from pathlib import Path
from shutil import copy2

VALID_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def find_species_images(root: Path) -> dict[str, list[Path]]:
    species_images: dict[str, list[Path]] = {}
    if not root.exists():
        raise FileNotFoundError(f"known_species root not found: {root}")
    for species_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        species_name = species_dir.name.strip()
        if not species_name:
            continue
        images = [path for path in species_dir.iterdir() if path.suffix.lower() in VALID_EXTENSIONS and path.is_file()]
        if images:
            species_images[species_name] = sorted(images)
    return species_images


def split_images(images: list[Path], train_ratio: float, val_ratio: float) -> tuple[list[Path], list[Path], list[Path]]:
    random.shuffle(images)
    n = len(images)
    if n == 1:
        return images, [], []
    if n == 2:
        return images[:1], images[1:], []

    n_train = max(1, int(n * train_ratio))
    n_val = int(n * val_ratio)
    if n_train + n_val >= n:
        n_val = 1
        n_train = max(1, n - 1)
    n_test = n - n_train - n_val
    train = images[:n_train]
    val = images[n_train:n_train + n_val]
    test = images[n_train + n_val:]
    if n_val == 0 and n > 1:
        if train:
            val = [train.pop()]
    if n_test == 0 and n > 2:
        if train:
            test = [train.pop()]
    return train, val, test


def copy_split(images: list[Path], destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    for image in images:
        copy2(image, destination / image.name)


def create_dataset(source_root: Path, output_root: Path, train_ratio: float = 0.8, val_ratio: float = 0.1) -> None:
    species_images = find_species_images(source_root)
    if not species_images:
        raise ValueError(f"No species images found in {source_root}")

    # Only include classes with enough samples for a classification split.
    species_images = {
        species: images
        for species, images in species_images.items()
        if len(images) >= 2
    }
    skipped = [species for species, images in find_species_images(source_root).items() if len(images) < 2]
    if skipped:
        print(f"Skipping species with too few examples for classification: {', '.join(skipped)}")
    if not species_images:
        raise ValueError("No species have enough examples for classification training; need at least 2 images per species.")

    output_root = output_root.resolve()
    for subset in ("train", "val", "test"):
        subset_root = output_root / subset
        if subset_root.exists():
            shutil.rmtree(subset_root)
        subset_root.mkdir(parents=True, exist_ok=True)

    class_names: list[str] = []
    summary = []
    for label, (species, images) in enumerate(species_images.items()):
        train, val, test = split_images(images, train_ratio, val_ratio)
        class_names.append(species)
        copy_split(train, output_root / "train" / species)
        copy_split(val, output_root / "val" / species)
        copy_split(test, output_root / "test" / species)
        summary.append((label, species, len(train), len(val), len(test), len(images)))

    names_text = "\n".join(f"  - {name}" for name in class_names)
    data_yaml = output_root / "data.yaml"
    data_yaml.write_text(
        """path: %s
train: %s
val: %s
test: %s
names:
%s
""" % (
            output_root.resolve().as_posix(),
            (output_root / "train").resolve().as_posix(),
            (output_root / "val").resolve().as_posix(),
            (output_root / "test").resolve().as_posix(),
            names_text,
        ),
        encoding="utf-8",
    )

    ndjson_file = output_root / ".ndjson.yaml"
    ndjson_file.write_text(
        "names:\n" + "\n".join(f"  - {name}" for name in class_names) + "\n",
        encoding="utf-8",
    )

    print(f"Wrote classification dataset to {output_root}")
    print(f"Classes: {len(class_names)}")
    for label, species, n_train, n_val, n_test, total in summary:
        print(f"- {label} ({species}): train={n_train}, val={n_val}, test={n_test}, total={total}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare a YOLO classification dataset from known species folders")
    parser.add_argument("--source", type=Path, default=Path("data/known_species"), help="Root folder containing species directories")
    parser.add_argument("--output", type=Path, default=Path("data/species_classification"), help="Output dataset root")
    parser.add_argument("--train-ratio", type=float, default=0.8)
    parser.add_argument("--val-ratio", type=float, default=0.1)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--balance", action="store_true", help="Oversample training classes to balance class counts")
    parser.add_argument("--augment", action="store_true", help="Create simple augmented variants for training images")
    parser.add_argument("--augment-count", type=int, default=0, help="Number of augmented images to create per original (train only)")
    args = parser.parse_args()
    random.seed(args.seed)
    # If user requested balance/augmentation, call the module-level implementation from src if available
    try:
        from src.animal_ai.species_learning import prepare_species_dataset as _prepare
        _prepare(args.source, args.output, train_ratio=args.train_ratio, val_ratio=args.val_ratio, seed=args.seed, balance=args.balance, augment=args.augment, augment_count=args.augment_count)
    except Exception:
        # Fall back to local implementation if src module is unavailable
        create_dataset(args.source, args.output, args.train_ratio, args.val_ratio)


if __name__ == "__main__":
    main()


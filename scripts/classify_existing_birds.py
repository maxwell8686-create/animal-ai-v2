from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

import yaml
from ultralytics import YOLO

from animal_ai.config import load_config
from animal_ai.species_learning import species_prediction_decision
from animal_ai.storage.schema import migrate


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


def load_class_names(model: YOLO) -> dict[int, str]:
    names = model.names if isinstance(model.names, dict) else dict(enumerate(model.names))
    if all(str(value).isdigit() for value in names.values()):
        data_yaml = Path('data/species_classification/data.yaml')
        if data_yaml.exists():
            raw = yaml.safe_load(data_yaml.read_text(encoding='utf-8')) or {}
            yaml_names = raw.get('names', []) or []
            if isinstance(yaml_names, list) and len(yaml_names) == len(names):
                return {index: str(name) for index, name in enumerate(yaml_names)}
    return {int(index): str(name) for index, name in names.items()}


def classify_existing_birds(
    database_path: Path,
    model_path: Path,
    min_confidence: float,
    min_margin: float,
    overwrite: bool,
    device: str,
) -> tuple[int, int, int]:
    connection = sqlite3.connect(database_path)
    connection.row_factory = sqlite3.Row
    migrate(connection)

    model = YOLO(str(model_path))
    class_names = load_class_names(model)
    unknown_species_id = resolve_species_id(connection, "Unknown Bird")

    sql = """
        SELECT id, crop_path
        FROM detections
        WHERE detected_label='bird'
          AND crop_path IS NOT NULL
    """
    params: tuple[object, ...] = ()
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
        if not results:
            continue
        result = results[0]
        probs = result.probs
        if probs is None:
            continue
        confidences = [float(value) for value in probs.data.detach().cpu().tolist()]
        top_index, _confidence, _margin = species_prediction_decision(
            confidences,
            min_confidence=min_confidence,
            min_margin=min_margin,
        )
        if top_index is not None:
            species_name = class_names[top_index]
            species_id = resolve_species_id(connection, species_name)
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
            print(f"Processed {processed}/{len(rows)} bird detections")

    connection.commit()
    connection.close()
    return processed, assigned, unknown


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify existing bird detections into species")
    parser.add_argument("--config", type=Path, default=Path("configs/development.yaml"))
    parser.add_argument("--model", type=Path, default=Path("models/species_yolov8n-cls.pt"))
    parser.add_argument("--min-confidence", type=float, default=0.0)
    parser.add_argument("--min-margin", type=float, default=0.15)
    parser.add_argument("--device", type=str, default="cpu")
    parser.add_argument("--overwrite", action="store_true", help="Reclassify detections even when species_id is already set")
    args = parser.parse_args()

    cfg = load_config(args.config)
    processed, assigned, unknown = classify_existing_birds(
        database_path=cfg.paths.database,
        model_path=args.model,
        min_confidence=args.min_confidence,
        min_margin=args.min_margin,
        overwrite=args.overwrite,
        device=args.device,
    )
    print(f"Processed {processed} bird detections")
    print(f"Assigned known species: {assigned}")
    print(f"Assigned Unknown Bird: {unknown}")


if __name__ == "__main__":
    main()


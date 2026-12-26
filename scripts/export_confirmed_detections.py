from __future__ import annotations

import argparse
import shutil
import sqlite3
from pathlib import Path

from animal_ai.config import load_config
from animal_ai.storage.schema import migrate


def sanitize_species_name(species_name: str) -> str:
    return species_name.replace('/', '_').replace('\\', '_').strip()


def export_confirmed_detections(database_path: Path, known_species_root: Path) -> dict[str, int]:
    connection = sqlite3.connect(database_path)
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
        destination_dir = known_species_root / species_name
        destination_dir.mkdir(parents=True, exist_ok=True)
        destination_path = destination_dir / f"reviewed_{int(row['id'])}_{crop_path.name}"
        if destination_path.exists():
            continue
        shutil.copy2(crop_path, destination_path)
        exported[species_name] = exported.get(species_name, 0) + 1

    connection.close()
    return exported


def main() -> None:
    parser = argparse.ArgumentParser(description="Export accepted detections into known species folders")
    parser.add_argument("--config", type=Path, default=Path("configs/development.yaml"))
    args = parser.parse_args()

    cfg = load_config(args.config)
    exported = export_confirmed_detections(cfg.paths.database, cfg.paths.known_species_root)
    if not exported:
        print("No confirmed detections were exported.")
        return
    for species_name, count in sorted(exported.items()):
        print(f"{species_name}: exported {count}")


if __name__ == "__main__":
    main()

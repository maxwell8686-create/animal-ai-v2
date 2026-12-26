from __future__ import annotations

import argparse
from pathlib import Path

from animal_ai.config import load_config
from animal_ai.storage.repository import RegistryRepository


def auto_create_tracked_animals(database_path: Path, birds_only: bool) -> list[tuple[str, int, int]]:
    repo = RegistryRepository(database_path)
    try:
        return repo.auto_group_untracked_detections(birds_only=birds_only)
    finally:
        repo.close()


def auto_identify_australian_magpies(database_path: Path) -> tuple[int, list[tuple[str, int, int]]]:
    repo = RegistryRepository(database_path)
    try:
        assigned_species = repo.assign_species_from_source_paths()
        identified = repo.auto_identify_species_visits()
        species_updates, renamed_magpies = repo.repair_tracked_animals_from_detections()
        if species_updates or renamed_magpies:
            print(
                f"Repaired tracked animals: {species_updates} species update(s), "
                f"{renamed_magpies} Magpie ID(s)"
            )
        return assigned_species, identified
    finally:
        repo.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Auto-create tracked animal groups for classified detections")
    parser.add_argument("--config", type=Path, default=Path("configs/development.yaml"))
    parser.add_argument("--all-species", action="store_true", help="Group all species, not just bird detections")
    parser.add_argument(
        "--australian-magpies",
        action="store_true",
        help="Infer Australian Magpies from source paths and create unique AMAG IDs",
    )
    args = parser.parse_args()

    cfg = load_config(args.config)
    if args.australian_magpies:
        assigned_species, identified = auto_identify_australian_magpies(cfg.paths.database)
        print(f"Source-path identified Australian Magpies: {assigned_species} detection(s)")
        if not identified:
            print("No untracked Australian Magpie detections were found.")
            return
        for species_name, animal_id, updated in identified:
            print(f"{species_name}: animal_id={animal_id}, detections_assigned={updated}")
        return

    results = auto_create_tracked_animals(cfg.paths.database, birds_only=not args.all_species)
    if not results:
        print("No untracked classified detections were found.")
        return
    for species_name, animal_id, updated in results:
        print(f"{species_name}: animal_id={animal_id}, detections_grouped={updated}")


if __name__ == "__main__":
    main()


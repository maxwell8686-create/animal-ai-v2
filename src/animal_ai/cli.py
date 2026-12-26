"""Command-line entry points."""

from __future__ import annotations

import argparse
from pathlib import Path
from urllib.request import urlretrieve

from dataclasses import replace

from animal_ai.config import ScanFilter, load_config
from animal_ai.detection import VideoDetector
from animal_ai.embeddings import backfill_embeddings, rebuild_animal_embeddings
from animal_ai.species_learning import (
    DEFAULT_SPECIES_DATASET,
    classify_bird_detections,
    run_learning_pipeline,
)
from animal_ai.storage.repository import RegistryRepository


COCO_ANIMAL_LABELS = (
    "bird",
    "cat",
    "dog",
    "horse",
    "sheep",
    "cow",
    "elephant",
    "bear",
    "zebra",
    "giraffe",
    "possum",
)


def _full_rescan_config(config):
    # For full rescans keep the configured detection labels only.
    # The previous behavior appended a large COCO-derived list (including elephants)
    # which is inappropriate for location-specific deployments (eg. Victoria, Australia).
    return replace(
        config,
        scan_filter=ScanFilter(modified_date="any", start_hour=None, end_hour=None),
        detection=replace(config.detection, labels=config.detection.labels),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="animal-ai")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init-db", "detect", "serve", "download-model", "learn-species", "classify-species", "embeddings", "auto-accept-identities", "cleanup-animals"):
        command = commands.add_parser(name)
        command.add_argument("--config", type=Path, default=Path("configs/development.yaml"))
        if name == "serve":
            command.add_argument("--port", type=int, default=5050)
        if name == "detect":
            command.add_argument(
                "--full-rescan",
                action="store_true",
                help="Rescan every video from frame 0 while preserving accepted detections",
            )
            command.add_argument(
                "--fast-scan",
                action="store_true",
                help="Use lighter detection settings for long all-video scans",
            )
        if name in {"learn-species", "classify-species"}:
            command.add_argument("--dataset", type=Path, default=DEFAULT_SPECIES_DATASET)
            command.add_argument("--species-model", type=Path, default=Path("models/species_yolov8n-cls.pt"))
            command.add_argument("--min-confidence", type=float, default=0.65)
            command.add_argument(
                "--min-margin",
                type=float,
                default=0.15,
                help="Minimum confidence gap between the best and second-best species",
            )
            command.add_argument("--device", type=str, default="cpu")
            command.add_argument("--overwrite", action="store_true")
        if name == "learn-species":
            command.add_argument("--base-model", type=Path, default=Path("yolov8n-cls.pt"))
            command.add_argument("--epochs", type=int, default=12)
            command.add_argument("--batch", type=int, default=8)
            command.add_argument("--imgsz", type=int, default=224)
        if name == "embeddings":
            command.add_argument("--limit", type=int, default=None)
        if name == "auto-accept-identities":
            command.add_argument("--threshold", type=float, default=0.9)
            command.add_argument("--min-margin", type=float, default=0.03)
            command.add_argument("--limit", type=int, default=None)
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if args.command == "detect":
        if bool(getattr(args, "full_rescan", False)):
            config = _full_rescan_config(config)
        if bool(getattr(args, "fast_scan", False)):
            config = replace(
                config,
                detection=replace(
                    config.detection,
                    image_size=min(config.detection.image_size, 480),
                    frame_stride=max(config.detection.frame_stride, 15),
                    batch_size=max(config.detection.batch_size, 6),
                ),
            )
    if args.command == "init-db":
        repository = RegistryRepository(config.paths.database)
        try:
            print(f"Database ready: {config.paths.database}")
            return 0
        finally:
            repository.close()
    if args.command == "download-model":
        destination = config.paths.model
        if destination.exists():
            print(f"Model already exists: {destination}")
            return 0
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_suffix(".download")
        print("Downloading YOLOv8 nano model...")
        urlretrieve("https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt", temporary)
        temporary.replace(destination)
        print(f"Model ready: {destination}")
        return 0
    if args.command == "serve":
        from animal_ai.web.app import create_app
        print(f"Dashboard: http://127.0.0.1:{args.port}")
        create_app(config).run(host="127.0.0.1", port=args.port, debug=False)
        return 0
    if args.command == "learn-species":
        result = run_learning_pipeline(
            config,
            args.dataset,
            args.species_model,
            args.base_model,
            args.epochs,
            args.batch,
            args.imgsz,
            args.min_confidence,
            args.min_margin,
            args.device,
            args.overwrite,
        )
        print(f"Dataset classes: {result['dataset']}")
        print(f"Exported confirmed examples: {result['exported'] or {}}")
        print(f"Species model ready: {result['model']}")
        print(
            f"Classified bird detections: processed={result['processed']}, "
            f"assigned={result['assigned']}, unknown={result['unknown']}"
        )
        return 0
    if args.command == "classify-species":
        if not args.species_model.exists():
            raise FileNotFoundError(f"Species model not found: {args.species_model}")
        processed, assigned, unknown = classify_bird_detections(
            config,
            args.species_model,
            args.dataset,
            min_confidence=args.min_confidence,
            min_margin=args.min_margin,
            overwrite=args.overwrite,
            device=args.device,
        )
        print(f"Classified bird detections: processed={processed}, assigned={assigned}, unknown={unknown}")
        return 0
    if args.command == "embeddings":
        written, updated = backfill_embeddings(config, limit=args.limit)
        print(f"Detection embeddings written: {written}")
        print(f"Animal fingerprints updated: {updated}")
        return 0
    if args.command == "auto-accept-identities":
        repository = RegistryRepository(config.paths.database)
        try:
            accepted = repository.auto_accept_identity_matches(
                threshold=args.threshold,
                min_margin=args.min_margin,
                limit=args.limit,
            )
            print(
                f"Auto-accepted identity matches: {len(accepted)} "
                f"at {args.threshold * 100:.0f}%+ with {args.min_margin * 100:.0f}%+ margin"
            )
            for item in accepted[:20]:
                print(
                    f"- detection {item['detection_id']} -> "
                    f"{item['animal_name'] or item['animal_id']} "
                    f"({item['species_name']}, {item['score'] * 100:.1f}%)"
                )
            if len(accepted) > 20:
                print(f"... {len(accepted) - 20} more")
            return 0
        finally:
            repository.close()
    if args.command == "cleanup-animals":
        repository = RegistryRepository(config.paths.database)
        try:
            deleted = repository.delete_empty_animals()
            print(f"Deleted empty tracked animals: {deleted}")
            return 0
        finally:
            repository.close()

    repository = RegistryRepository(config.paths.database)
    try:
        synced = repository.sync_reference_folder(config.paths.known_species_root)
        if synced:
            print(f"Reference sync: {synced} image(s)")
        detector = VideoDetector(
            config,
            repository,
            force_rescan=bool(getattr(args, "full_rescan", False)),
            preserve_confirmed=bool(getattr(args, "full_rescan", False)),
        )
        print(f"Detection device: {detector.device_description()}")
        videos, detections = detector.process_all()
        magpie_species = repository.assign_species_from_source_paths()
        if magpie_species:
            print(f"Source-path identified Australian Magpies: {magpie_species} detection(s)")
        identified = repository.auto_identify_species_visits()
        identified_total = sum(item[2] for item in identified)
        if identified_total:
            print(
                f"Assigned unique Australian Magpie IDs: {len(identified)} bird(s), "
                f"{identified_total} visit detection(s)"
            )
        species_updates, renamed_magpies = repository.repair_tracked_animals_from_detections()
        if species_updates or renamed_magpies:
            print(
                f"Repaired tracked animals: {species_updates} species update(s), "
                f"{renamed_magpies} Magpie ID(s)"
            )
        species_model = Path("models/species_yolov8n-cls.pt")
        if species_model.exists():
            processed, assigned, unknown = classify_bird_detections(
                config,
                species_model,
                DEFAULT_SPECIES_DATASET,
                min_confidence=0.65,
                min_margin=0.15,
                overwrite=False,
                device=config.detection.device,
            )
            if processed:
                print(
                    f"Species-classified bird detections: processed={processed}, "
                    f"assigned={assigned}, unknown={unknown}"
                )
            learned_groups = repository.auto_identify_learned_species_visits()
            learned_total = sum(item[2] for item in learned_groups)
            if learned_total:
                print(
                    f"Tracked learned species visits: {len(learned_groups)} animal(s), "
                    f"{learned_total} detection(s)"
                )
        written, updated = backfill_embeddings(config)
        if written or updated:
            print(
                f"Updated identity fingerprints: {written} detection embedding(s), "
                f"{updated} animal fingerprint(s)"
            )
        accepted = repository.auto_accept_identity_matches(threshold=0.9, min_margin=0.03)
        if accepted:
            from animal_ai.web.app import _identity_acceptance_summary

            print("Auto-accepted identity matches: " f"{len(accepted)} at 90%+ with 3%+ margin")
            summary = _identity_acceptance_summary(accepted)
            if summary:
                print(f"Auto-accepted IDs: {summary}")
            updated_after_accept = rebuild_animal_embeddings(repository.connection)
            if updated_after_accept:
                print(f"Refreshed animal fingerprints after auto-accept: {updated_after_accept}")
        print(f"Complete: {videos} video(s), {detections} detection(s)")
        return 0
    finally:
        repository.close()


if __name__ == "__main__":
    raise SystemExit(main())


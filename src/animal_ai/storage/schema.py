"""
Animal AI v2
Stage 2.1
Database schema and default species seeding.
"""

from __future__ import annotations

import sqlite3

# ------------------------------------------------------------
# Default Species
# ------------------------------------------------------------

DEFAULT_SPECIES = [

    # Birds
    ("Australian Magpie", "bird"),
    ("Pied Currawong", "bird"),
    ("Grey Currawong", "bird"),
    ("Grey Butcherbird", "bird"),
    ("Laughing Kookaburra", "bird"),
    ("Noisy Miner", "bird"),
    ("Red Wattlebird", "bird"),
    ("Little Wattlebird", "bird"),
    ("Noisy Friarbird", "bird"),
    ("Rainbow Lorikeet", "bird"),
    ("Musk Lorikeet", "bird"),
    ("Purple-crowned Lorikeet", "bird"),
    ("Crimson Rosella", "bird"),
    ("Eastern Rosella", "bird"),
    ("Sulphur-crested Cockatoo", "bird"),
    ("Galah", "bird"),
    ("Little Corella", "bird"),
    ("Long-billed Corella", "bird"),
    ("Gang-gang Cockatoo", "bird"),
    ("Yellow-tailed Black Cockatoo", "bird"),
    ("Australian Raven", "bird"),
    ("Little Raven", "bird"),
    ("Magpie-lark", "bird"),
    ("Superb Fairy-wren", "bird"),
    ("Red-browed Finch", "bird"),
    ("Willie Wagtail", "bird"),
    ("Grey Fantail", "bird"),
    ("Welcome Swallow", "bird"),
    ("Silver Gull", "bird"),
    ("Masked Lapwing", "bird"),
    ("Australian White Ibis", "bird"),
    ("Pacific Black Duck", "bird"),
    ("Australian Wood Duck", "bird"),
    ("Black Swan", "bird"),
    ("Tawny Frogmouth", "bird"),
    ("Powerful Owl", "bird"),
    ("Barn Owl", "bird"),
    ("Common Blackbird", "bird"),
    ("Common Myna", "bird"),
    ("Common Starling", "bird"),
    ("Rock Dove (Feral Pigeon)", "bird"),
    ("Spotted Dove", "bird"),
    ("Unknown Bird", "bird"),

    # Mammals
    ("Cat", "mammal"),
    ("Dog", "mammal"),
    ("Fox", "mammal"),
    ("Possum", "mammal"),
    ("Rabbit", "mammal"),

    # Misc
    ("Unknown Animal", "unknown"),
]


# ------------------------------------------------------------
# Seed Species
# ------------------------------------------------------------

def seed_species(connection: sqlite3.Connection) -> None:
    """Populate the species table once."""

    count = connection.execute(
        "SELECT COUNT(*) FROM species"
    ).fetchone()[0]

    if count > 0:
        return

    with connection:
        connection.executemany(
            """
            INSERT INTO species
            (common_name, animal_group)
            VALUES (?, ?)
            """,
            DEFAULT_SPECIES,
        )

# ------------------------------------------------------------
# Migration
# ------------------------------------------------------------

def migrate(connection: sqlite3.Connection) -> None:

    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")

    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS species
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            scientific_name TEXT,
            animal_group TEXT NOT NULL DEFAULT 'unknown'
        );

        CREATE TABLE IF NOT EXISTS animals
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
            name TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS animal_traits
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
            trait_name TEXT NOT NULL,
            trait_value TEXT,
            observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS videos
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            path TEXT NOT NULL UNIQUE,
            size_bytes INTEGER,
            modified_ns INTEGER,
            fps REAL,
            frame_count INTEGER,
            duration_seconds REAL,
            last_frame_scanned INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'processing',
            error_message TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            processed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS frames
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            frame_number INTEGER NOT NULL,
            timestamp_seconds REAL,
            UNIQUE(video_id, frame_number)
        );

        CREATE TABLE IF NOT EXISTS detections
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            frame_id INTEGER NOT NULL REFERENCES frames(id) ON DELETE CASCADE,
            detected_label TEXT NOT NULL,
            confidence REAL NOT NULL,
            x1 INTEGER NOT NULL,
            y1 INTEGER NOT NULL,
            x2 INTEGER NOT NULL,
            y2 INTEGER NOT NULL,
            crop_path TEXT,
            model_name TEXT,
            species_id INTEGER REFERENCES species(id),
            animal_id INTEGER REFERENCES animals(id),
            review_status TEXT NOT NULL DEFAULT 'unreviewed',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS reviews
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            detection_id INTEGER NOT NULL REFERENCES detections(id) ON DELETE CASCADE,
            reviewer TEXT NOT NULL,
            action TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT '',
            reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS reference_images
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE CASCADE,
            image_path TEXT NOT NULL UNIQUE,
            approved INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS detection_labels
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            detection_id INTEGER NOT NULL REFERENCES detections(id) ON DELETE CASCADE,
            species_id INTEGER REFERENCES species(id),
            label TEXT NOT NULL,
            is_correct INTEGER NOT NULL DEFAULT 0,
            reviewer TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS detection_embeddings
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            detection_id INTEGER NOT NULL REFERENCES detections(id) ON DELETE CASCADE UNIQUE,
            vector BLOB NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS animal_embeddings
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE UNIQUE,
            vector BLOB NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS animal_merge_history
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kept_animal_id INTEGER REFERENCES animals(id) ON DELETE SET NULL,
            merged_animal_id INTEGER,
            kept_name TEXT,
            merged_name TEXT,
            species_id INTEGER REFERENCES species(id) ON DELETE SET NULL,
            match_score REAL,
            method TEXT NOT NULL DEFAULT 'manual',
            moved_detections INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS animal_comparison_decisions
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            left_animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
            right_animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
            decision TEXT NOT NULL,
            reviewer TEXT NOT NULL DEFAULT 'local user',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(left_animal_id, right_animal_id, decision)
        );
        """
    )

    # Fix legacy schemas: add missing animals.name column and preserve existing labels.
    animal_info = connection.execute("PRAGMA table_info(animals)").fetchall()
    columns = [row[1] for row in animal_info]
    if animal_info and "name" not in columns:
        connection.execute("ALTER TABLE animals ADD COLUMN name TEXT")
        if "individual_code" in columns:
            connection.execute("UPDATE animals SET name=individual_code WHERE name IS NULL AND individual_code IS NOT NULL")
    elif animal_info and "individual_code" in columns:
        needs_name_backfill = connection.execute(
            "SELECT 1 FROM animals WHERE (name IS NULL OR name='') AND individual_code IS NOT NULL LIMIT 1"
        ).fetchone()
        if needs_name_backfill:
            connection.execute("UPDATE animals SET name=individual_code WHERE (name IS NULL OR name='') AND individual_code IS NOT NULL")

    trait_info = connection.execute("PRAGMA table_info(animal_traits)").fetchall()
    trait_columns = [row[1] for row in trait_info]
    if trait_info and "trait_value" not in trait_columns:
        connection.execute("ALTER TABLE animal_traits ADD COLUMN trait_value TEXT")
        trait_columns.append("trait_value")
    if trait_info and "value" in trait_columns and "trait_value" in trait_columns:
        needs_trait_backfill = connection.execute(
            "SELECT 1 FROM animal_traits WHERE trait_value IS NULL AND value IS NOT NULL LIMIT 1"
        ).fetchone()
        if needs_trait_backfill:
            connection.execute("UPDATE animal_traits SET trait_value=value WHERE trait_value IS NULL AND value IS NOT NULL")

    video_info = connection.execute("PRAGMA table_info(videos)").fetchall()
    video_columns = [row[1] for row in video_info]
    if video_info and "last_frame_scanned" not in video_columns:
        connection.execute("ALTER TABLE videos ADD COLUMN last_frame_scanned INTEGER NOT NULL DEFAULT 0")
    needs_video_backfill = connection.execute(
        "SELECT 1 FROM videos WHERE last_frame_scanned IS NULL LIMIT 1"
    ).fetchone()
    if needs_video_backfill:
        connection.execute("UPDATE videos SET last_frame_scanned=0 WHERE last_frame_scanned IS NULL")

    # Seed only if the table is empty.
    seed_species(connection)


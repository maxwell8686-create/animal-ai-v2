import sqlite3
import tempfile
from pathlib import Path
import math

import numpy as np

from animal_ai.storage.repository import RegistryRepository
from animal_ai.storage.schema import migrate


def test_schema_creates_registry_tables():
    connection = sqlite3.connect(":memory:")
    migrate(connection)
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"videos", "frames", "detections", "species", "animals", "animal_traits", "reviews"} <= tables
    connection.close()


def test_legacy_animals_table_adds_name_and_allows_new_animals():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.executescript('''
            CREATE TABLE species (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                scientific_name TEXT,
                animal_group TEXT NOT NULL DEFAULT 'unknown'
            );
            CREATE TABLE animals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
                individual_code TEXT NOT NULL,
                identity_status TEXT DEFAULT 'unconfirmed',
                first_seen_at TEXT,
                last_seen_at TEXT,
                representative_image_path TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO species (common_name, animal_group) VALUES ('Cat', 'mammal');
            INSERT INTO animals (species_id, individual_code) VALUES (1, 'legacy-1');
        ''')
        connection.commit()
        connection.close()

        repo = RegistryRepository(db_path)
        try:
            columns = [row["name"] for row in repo.connection.execute('PRAGMA table_info(animals)').fetchall()]
            assert "name" in columns
            assert tuple(repo.connection.execute("SELECT name, individual_code FROM animals").fetchone()) == ("legacy-1", "legacy-1")

            new_animal_id = repo.create_animal(1)
            new_row = tuple(repo.connection.execute("SELECT name, individual_code FROM animals WHERE id=?", (new_animal_id,)).fetchone())
            assert new_row == ("Cat #1", "Cat #1")
        finally:
            repo.close()


def test_create_animal_reuses_existing_individual_code_for_same_species():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.executescript('''
            CREATE TABLE species (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                scientific_name TEXT,
                animal_group TEXT NOT NULL DEFAULT 'unknown'
            );
            CREATE TABLE animals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
                individual_code TEXT NOT NULL UNIQUE,
                name TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO species (common_name, animal_group) VALUES ('Cat', 'mammal');
            INSERT INTO animals (species_id, individual_code, name) VALUES (1, 'cat-001', 'cat-001');
        ''')
        connection.commit()
        connection.close()

        repo = RegistryRepository(db_path)
        try:
            reused_id = repo.create_animal(1, 'cat-001')
            assert reused_id == 1
            assert repo.connection.execute("SELECT COUNT(*) FROM animals").fetchone()[0] == 1
        finally:
            repo.close()


def test_create_animal_rejects_existing_individual_code_for_different_species():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.executescript('''
            CREATE TABLE species (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                scientific_name TEXT,
                animal_group TEXT NOT NULL DEFAULT 'unknown'
            );
            CREATE TABLE animals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
                individual_code TEXT NOT NULL UNIQUE,
                name TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO species (common_name, animal_group) VALUES ('Cat', 'mammal');
            INSERT INTO species (common_name, animal_group) VALUES ('Dog', 'mammal');
            INSERT INTO animals (species_id, individual_code, name) VALUES (1, 'shared-001', 'shared-001');
        ''')
        connection.commit()
        connection.close()

        repo = RegistryRepository(db_path)
        try:
            try:
                repo.create_animal(2, 'shared-001')
            except ValueError as exc:
                assert str(exc) == 'That individual ID is already assigned to a different species'
            else:
                raise AssertionError('Expected ValueError for conflicting individual_code')
        finally:
            repo.close()


def test_create_animal_picks_next_available_generated_name():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.executescript('''
            CREATE TABLE species (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                scientific_name TEXT,
                animal_group TEXT NOT NULL DEFAULT 'unknown'
            );
            CREATE TABLE animals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
                individual_code TEXT NOT NULL UNIQUE,
                name TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO species (common_name, animal_group) VALUES ('Australian Magpie', 'bird');
            INSERT INTO animals (species_id, individual_code, name) VALUES (1, 'Australian Magpie #1', 'Australian Magpie #1');
            INSERT INTO animals (species_id, individual_code, name) VALUES (1, 'Australian Magpie #3', 'Australian Magpie #3');
        ''')
        connection.commit()
        connection.close()

        repo = RegistryRepository(db_path)
        try:
            animal_id = repo.create_animal(1)
            row = repo.connection.execute("SELECT individual_code, name FROM animals WHERE id=?", (animal_id,)).fetchone()
            assert tuple(row) == ('Australian Magpie #2', 'Australian Magpie #2')
        finally:
            repo.close()


def test_high_confidence_magpie_is_excluded_from_review_queue():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'Australian Magpie', 0.95, 0, 0, 10, 10, 'unreviewed');
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'Cat', 0.60, 0, 0, 10, 10, 'unreviewed');
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        queue = repo.review_queue(exclude_labels=['magpie'], exclude_threshold=0.9)
        assert all('magpie' not in item['detected_label'].lower() for item in queue)
        assert any(item['detected_label'] == 'Cat' for item in queue)
    finally:
        repo.close()


def test_legacy_animal_traits_adds_trait_value_column():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.executescript('''
            CREATE TABLE species (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                scientific_name TEXT,
                animal_group TEXT NOT NULL DEFAULT 'unknown'
            );
            CREATE TABLE animals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
                name TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE animal_traits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
                trait_name TEXT NOT NULL,
                observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO species (common_name, animal_group) VALUES ('Bird', 'bird');
            INSERT INTO animals (species_id, name) VALUES (1, 'Test Bird');
            INSERT INTO animal_traits (animal_id, trait_name) VALUES (1, 'age');
        ''')
        connection.commit()
        connection.close()

        connection = sqlite3.connect(db_path)
        connection.row_factory = sqlite3.Row
        migrate(connection)
        columns = [row['name'] for row in connection.execute('PRAGMA table_info(animal_traits)').fetchall()]
        assert 'trait_value' in columns
        connection.close()


def test_review_detection_stores_individual_traits():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    connection.executescript('''
        INSERT INTO species (common_name, animal_group) VALUES ('Bird', 'bird');
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'bird', 0.80, 0, 0, 10, 10, 'unreviewed');
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        repo.review_detection(
            detection_id=1,
            species_id=1,
            accepted=True,
            reviewer='tester',
            note='Confirmed juvenile female',
            animal_id=None,
            individual_code='Bird-001',
            age='Juvenile',
            sex='Female',
        )

        animals = repo.known_animals()
        assert len(animals) == 1
        animal = animals[0]
        assert animal['name'] == 'Bird-001'
        assert animal['age'] == 'Juvenile'
        assert animal['sex'] == 'Female'
        assert animal['visits'] == 1
    finally:
        repo.close()


def test_legacy_animal_traits_with_value_column_accept_review_traits():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.row_factory = sqlite3.Row
        connection.executescript('''
            CREATE TABLE species (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                common_name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                scientific_name TEXT,
                animal_group TEXT NOT NULL DEFAULT 'unknown'
            );
            CREATE TABLE animals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                species_id INTEGER NOT NULL REFERENCES species(id) ON DELETE RESTRICT,
                name TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE animal_traits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE,
                trait_name TEXT NOT NULL,
                value TEXT NOT NULL,
                confidence REAL,
                source TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'unreviewed',
                observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL UNIQUE,
                size_bytes INTEGER,
                modified_ns INTEGER,
                fps REAL,
                frame_count INTEGER,
                duration_seconds REAL,
                status TEXT NOT NULL DEFAULT 'processing',
                error_message TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                processed_at TEXT
            );
            CREATE TABLE frames (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                frame_number INTEGER NOT NULL,
                timestamp_seconds REAL,
                UNIQUE(video_id, frame_number)
            );
            CREATE TABLE detections (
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
            CREATE TABLE reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                detection_id INTEGER NOT NULL,
                reviewer TEXT NOT NULL,
                action TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE detection_labels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                detection_id INTEGER NOT NULL,
                species_id INTEGER,
                label TEXT NOT NULL,
                is_correct INTEGER NOT NULL DEFAULT 0,
                reviewer TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            INSERT INTO species (common_name, animal_group) VALUES ('Bird', 'bird');
            INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
            INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
            INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'bird', 0.80, 0, 0, 10, 10, 'unreviewed');
        ''')
        connection.commit()
        connection.close()

        repo = RegistryRepository(db_path)
        try:
            repo.review_detection(
                detection_id=1,
                species_id=1,
                accepted=True,
                reviewer='tester',
                individual_code='Legacy Bird',
                age='Adult',
                sex='Male',
            )
            traits = repo.connection.execute("SELECT trait_name, value, trait_value, source, review_status FROM animal_traits ORDER BY id").fetchall()
            assert [tuple(row) for row in traits] == [
                ('age', 'Adult', 'Adult', 'review', 'accepted'),
                ('sex', 'Male', 'Male', 'review', 'accepted'),
            ]
            animals = repo.known_animals()
            assert animals[0]['age'] == 'Adult'
            assert animals[0]['sex'] == 'Male'
        finally:
            repo.close()


def test_review_queue_includes_species_name_when_present():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (1, 'bird', 0.80, 0, 0, 10, 10, 'unreviewed', %d);
    ''' % species_id)

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        queue = repo.review_queue()
        assert queue[0]['species_name'] == 'Australian Magpie'
    finally:
        repo.close()


def test_review_detection_reuses_existing_animal_for_nearby_same_species_detection():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 200, 6.666, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 100, 3.333);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 118, 3.933);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (1, 'bird', 0.85, 0, 0, 10, 10, 'accepted', %d);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (2, 'bird', 0.82, 0, 0, 10, 10, 'unreviewed');
    ''' % species_id)

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        first_animal = repo.create_animal(species_id, 'Australian Magpie #1')
        repo.connection.execute("UPDATE detections SET animal_id=? WHERE id=1", (first_animal,))
        repo.connection.commit()

        repo.review_detection(
            detection_id=2,
            species_id=species_id,
            accepted=True,
            reviewer='tester',
        )
        row = repo.connection.execute("SELECT animal_id FROM detections WHERE id=2").fetchone()
        assert int(row[0]) == first_animal
    finally:
        repo.close()


def test_review_detection_creates_new_animal_when_existing_detection_is_far_away():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1000, 33.3, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 10, 0.333);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 800, 26.666);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (1, 'bird', 0.85, 0, 0, 10, 10, 'accepted', %d);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (2, 'bird', 0.82, 0, 0, 10, 10, 'unreviewed');
    ''' % species_id)

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        first_animal = repo.create_animal(species_id, 'Australian Magpie #1')
        repo.connection.execute("UPDATE detections SET animal_id=? WHERE id=1", (first_animal,))
        repo.connection.commit()

        repo.review_detection(
            detection_id=2,
            species_id=species_id,
            accepted=True,
            reviewer='tester',
        )
        assigned_animal = int(repo.connection.execute("SELECT animal_id FROM detections WHERE id=2").fetchone()[0])
        assert assigned_animal != first_animal
    finally:
        repo.close()


def test_accept_identity_match_marks_detection_reviewed_with_matched_animal():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'cat', 0.72, 0, 0, 10, 10, 'unreviewed');
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        animal_id = repo.create_animal(species_id, 'AMAG-0001')
        repo.accept_identity_match(
            1,
            {
                "animal_id": animal_id,
                "name": "AMAG-0001",
                "species_id": species_id,
                "species_name": "Australian Magpie",
                "score": 0.97,
            },
        )

        detection = repo.connection.execute(
            "SELECT species_id, animal_id, review_status FROM detections WHERE id=1"
        ).fetchone()
        review = repo.connection.execute(
            "SELECT reviewer, action, note FROM reviews WHERE detection_id=1"
        ).fetchone()

        assert int(detection["species_id"]) == int(species_id)
        assert int(detection["animal_id"]) == int(animal_id)
        assert detection["review_status"] == "accepted"
        assert review["reviewer"] == "identity auto-match"
        assert review["action"] == "confirmed"
        assert "97.0%" in review["note"]
    finally:
        repo.close()


def test_auto_accept_identity_matches_requires_clear_margin():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'bird', 0.72, 0, 0, 10, 10, 'unreviewed');
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        first_animal = repo.create_animal(species_id, 'AMAG-0001')
        second_animal = repo.create_animal(species_id, 'AMAG-0002')
        detection_vector = np.array([1.0, 0.0], dtype=np.float32)
        first_vector = np.array([0.97, math.sqrt(1 - 0.97**2)], dtype=np.float32)
        second_vector = np.array([0.96, math.sqrt(1 - 0.96**2)], dtype=np.float32)
        repo.connection.execute(
            "INSERT INTO detection_embeddings(detection_id, vector) VALUES (1, ?)",
            (detection_vector.tobytes(),),
        )
        repo.connection.execute(
            "INSERT INTO animal_embeddings(animal_id, vector) VALUES (?, ?)",
            (first_animal, first_vector.tobytes()),
        )
        repo.connection.execute(
            "INSERT INTO animal_embeddings(animal_id, vector) VALUES (?, ?)",
            (second_animal, second_vector.tobytes()),
        )
        repo.connection.commit()

        accepted = repo.auto_accept_identity_matches(threshold=0.9, min_margin=0.03)
        detection = repo.connection.execute("SELECT review_status FROM detections WHERE id=1").fetchone()

        assert accepted == []
        assert detection["review_status"] == "unreviewed"
    finally:
        repo.close()


def test_detector_mistakes_returns_magpies_with_cat_or_dog_raw_labels():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 2, 0.066, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 2, 0.066);
    ''')
    connection.execute(
        "INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (1, 'dog', 0.72, 0, 0, 10, 10, 'accepted', ?)",
        (species_id,),
    )
    connection.execute(
        "INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (2, 'bird', 0.82, 0, 0, 10, 10, 'accepted', ?)",
        (species_id,),
    )
    connection.commit()

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        mistakes = repo.detector_mistakes()

        assert len(mistakes) == 1
        assert mistakes[0]["detected_label"] == "dog"
        assert mistakes[0]["species_name"] == "Australian Magpie"
    finally:
        repo.close()


def test_fix_detector_mistakes_from_identity_accepts_strong_magpie_matches():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'dog', 0.72, 0, 0, 10, 10, 'unreviewed');
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        animal_id = repo.create_animal(species_id, 'AMAG-0001')
        detection_vector = np.array([1.0, 0.0], dtype=np.float32)
        animal_vector = np.array([0.92, math.sqrt(1 - 0.92**2)], dtype=np.float32)
        repo.connection.execute(
            "INSERT INTO detection_embeddings(detection_id, vector) VALUES (1, ?)",
            (detection_vector.tobytes(),),
        )
        repo.connection.execute(
            "INSERT INTO animal_embeddings(animal_id, vector) VALUES (?, ?)",
            (animal_id, animal_vector.tobytes()),
        )
        repo.connection.commit()

        fixed = repo.fix_detector_mistakes_from_identity(threshold=0.85, min_margin=0.03)
        detection = repo.connection.execute(
            "SELECT species_id, animal_id, review_status FROM detections WHERE id=1"
        ).fetchone()
        review = repo.connection.execute(
            "SELECT reviewer, action FROM reviews WHERE detection_id=1"
        ).fetchone()

        assert len(fixed) == 1
        assert int(detection["species_id"]) == int(species_id)
        assert int(detection["animal_id"]) == int(animal_id)
        assert detection["review_status"] == "accepted"
        assert review["reviewer"] == "detector mistake fixer"
        assert review["action"] == "confirmed"
    finally:
        repo.close()


def test_fix_detector_mistakes_from_identity_ignores_weak_margin():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status) VALUES (1, 'cat', 0.72, 0, 0, 10, 10, 'unreviewed');
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        first_animal = repo.create_animal(species_id, 'AMAG-0001')
        second_animal = repo.create_animal(species_id, 'AMAG-0002')
        detection_vector = np.array([1.0, 0.0], dtype=np.float32)
        first_vector = np.array([0.91, math.sqrt(1 - 0.91**2)], dtype=np.float32)
        second_vector = np.array([0.90, math.sqrt(1 - 0.90**2)], dtype=np.float32)
        repo.connection.execute(
            "INSERT INTO detection_embeddings(detection_id, vector) VALUES (1, ?)",
            (detection_vector.tobytes(),),
        )
        repo.connection.execute(
            "INSERT INTO animal_embeddings(animal_id, vector) VALUES (?, ?)",
            (first_animal, first_vector.tobytes()),
        )
        repo.connection.execute(
            "INSERT INTO animal_embeddings(animal_id, vector) VALUES (?, ?)",
            (second_animal, second_vector.tobytes()),
        )
        repo.connection.commit()

        fixed = repo.fix_detector_mistakes_from_identity(threshold=0.85, min_margin=0.03)
        detection = repo.connection.execute("SELECT review_status FROM detections WHERE id=1").fetchone()

        assert fixed == []
        assert detection["review_status"] == "unreviewed"
    finally:
        repo.close()


def test_known_animals_reports_visit_sessions_separate_from_detections():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 400, 13.333, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 10, 0.333);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 20, 0.666);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 300, 10.0);
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        animal_id = repo.create_animal(species_id, 'AMAG-0001')
        for frame_id in (1, 2, 3):
            repo.connection.execute(
                """
                INSERT INTO detections
                (frame_id, detected_label, confidence, x1, y1, x2, y2, animal_id, species_id, review_status)
                VALUES (?, 'bird', 0.9, 0, 0, 10, 10, ?, ?, 'accepted')
                """,
                (frame_id, animal_id, species_id),
            )
        repo.connection.commit()

        animal = repo.known_animals()[0]

        assert animal["detections"] == 3
        assert animal["visits"] == 3
        assert animal["visit_sessions"] == 2
    finally:
        repo.close()


def test_reset_species_to_unknown_makes_wrong_labels_reviewable_again():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    barn_owl_id = connection.execute("SELECT id FROM species WHERE common_name='Barn Owl'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 1, 0.033, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
    ''')

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        animal_id = repo.create_animal(barn_owl_id, 'Barn Owl #1')
        repo.connection.execute(
            """
            INSERT INTO detections
            (frame_id, detected_label, confidence, x1, y1, x2, y2, animal_id, species_id, review_status)
            VALUES (1, 'bird', 0.9, 0, 0, 10, 10, ?, ?, 'accepted')
            """,
            (animal_id, barn_owl_id),
        )
        repo.connection.commit()

        result = repo.reset_species_to_unknown(barn_owl_id)
        detection = repo.connection.execute(
            "SELECT species_id, animal_id, review_status FROM detections WHERE id=1"
        ).fetchone()
        animal = repo.connection.execute(
            "SELECT species_id, name FROM animals WHERE id=?",
            (animal_id,),
        ).fetchone()
        unknown_id = repo.connection.execute("SELECT id FROM species WHERE common_name='Unknown Bird'").fetchone()[0]

        assert result["detections"] == 1
        assert result["animals"] == 1
        assert int(detection["species_id"]) == int(unknown_id)
        assert detection["animal_id"] is None
        assert detection["review_status"] == "unreviewed"
        assert int(animal["species_id"]) == int(unknown_id)
        assert animal["name"] == f"Unknown Bird #{animal_id}"
    finally:
        repo.close()


def test_known_animals_hints_light_magpie_may_be_juvenile(tmp_path):
    import cv2

    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    crop_path = tmp_path / "light_magpie.jpg"
    cv2.imwrite(str(crop_path), np.full((32, 32, 3), 180, dtype=np.uint8))
    connection.executescript('''
        INSERT INTO animals (species_id,name) VALUES (1, 'AMAG-0001');
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 400, 13.333, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 10, 0.333);
    ''')
    connection.execute(
        """
        INSERT INTO detections
        (frame_id, detected_label, confidence, x1, y1, x2, y2, crop_path, animal_id, species_id, review_status)
        VALUES (1, 'bird', 0.9, 0, 0, 10, 10, ?, 1, ?, 'accepted')
        """,
        (str(crop_path), species_id),
    )
    connection.commit()

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        animal = repo.known_animals()[0]

        assert animal["age"] is None
        assert animal["age_hint"]["label"] == "Possible juvenile"
        assert animal["age_hint"]["reason"] == "lighter plumage"
    finally:
        repo.close()


def test_legacy_videos_table_adds_last_frame_scanned_column():
    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "animal_ai.db"
        connection = sqlite3.connect(db_path)
        connection.executescript('''
            CREATE TABLE videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL UNIQUE,
                size_bytes INTEGER,
                modified_ns INTEGER,
                fps REAL,
                frame_count INTEGER,
                duration_seconds REAL,
                status TEXT NOT NULL DEFAULT 'processing',
                error_message TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                processed_at TEXT
            );
            INSERT INTO videos (path, status) VALUES ('/tmp/legacy.mp4', 'processing');
        ''')
        connection.commit()
        connection.close()

        connection = sqlite3.connect(db_path)
        connection.row_factory = sqlite3.Row
        migrate(connection)
        columns = [row['name'] for row in connection.execute('PRAGMA table_info(videos)').fetchall()]
        assert 'last_frame_scanned' in columns
        value = connection.execute("SELECT last_frame_scanned FROM videos WHERE path='/tmp/legacy.mp4'").fetchone()[0]
        assert value == 0
        connection.close()


def test_repository_sets_busy_timeout(tmp_path: Path):
    repo = RegistryRepository(tmp_path / "animal_ai.db")
    try:
        timeout = repo.connection.execute("PRAGMA busy_timeout").fetchone()[0]
        assert timeout == 30000
    finally:
        repo.close()


def test_register_video_returns_complete_for_unchanged_complete_file(tmp_path: Path):
    video_path = tmp_path / "sample.avi"
    video_path.write_bytes(b"video-bytes")

    db_path = tmp_path / "animal_ai.db"
    repo = RegistryRepository(db_path)
    try:
        stat = video_path.stat()
        with repo.connection:
            repo.connection.execute(
                "INSERT INTO videos(path,size_bytes,modified_ns,fps,frame_count,duration_seconds,last_frame_scanned,status) VALUES (?,?,?,?,?,?,?,?)",
                (str(video_path), stat.st_size, stat.st_mtime_ns, 30.0, 100, 3.33, 100, 'complete'),
            )

        video_id, complete, resume_frame = repo.register_video(video_path, 30.0, 100)
        assert complete is True
        assert resume_frame == 100
        row = repo.connection.execute("SELECT status,last_frame_scanned FROM videos WHERE id=?", (video_id,)).fetchone()
        assert tuple(row) == ('complete', 100)
    finally:
        repo.close()


def test_register_video_resumes_failed_unchanged_file(tmp_path: Path):
    video_path = tmp_path / "resume.avi"
    video_path.write_bytes(b"video-bytes")

    db_path = tmp_path / "animal_ai.db"
    repo = RegistryRepository(db_path)
    try:
        stat = video_path.stat()
        with repo.connection:
            repo.connection.execute(
                "INSERT INTO videos(path,size_bytes,modified_ns,fps,frame_count,duration_seconds,last_frame_scanned,status,error_message) VALUES (?,?,?,?,?,?,?,?,?)",
                (str(video_path), stat.st_size, stat.st_mtime_ns, 30.0, 100, 3.33, 42, 'failed', 'interrupted'),
            )
            repo.connection.execute("INSERT INTO frames(video_id,frame_number,timestamp_seconds) VALUES (1, 3, 0.1)")

        video_id, complete, resume_frame = repo.register_video(video_path, 30.0, 100)
        assert complete is False
        assert resume_frame == 42
        row = repo.connection.execute("SELECT status,last_frame_scanned,error_message FROM videos WHERE id=?", (video_id,)).fetchone()
        assert tuple(row) == ('processing', 42, None)
        frame_count = repo.connection.execute("SELECT COUNT(*) FROM frames WHERE video_id=?", (video_id,)).fetchone()[0]
        assert frame_count == 1
    finally:
        repo.close()


def test_register_video_force_rescan_preserves_confirmed_detections(tmp_path: Path):
    video_path = tmp_path / "rescan.avi"
    video_path.write_bytes(b"video-bytes")

    db_path = tmp_path / "animal_ai.db"
    repo = RegistryRepository(db_path)
    try:
        stat = video_path.stat()
        with repo.connection:
            repo.connection.execute(
                "INSERT INTO videos(path,size_bytes,modified_ns,fps,frame_count,duration_seconds,last_frame_scanned,status) VALUES (?,?,?,?,?,?,?,?)",
                (str(video_path), stat.st_size, stat.st_mtime_ns, 30.0, 100, 3.33, 100, "complete"),
            )
            repo.connection.execute(
                "INSERT INTO frames(video_id,frame_number,timestamp_seconds) VALUES (1, 3, 0.1)"
            )
            repo.connection.execute(
                "INSERT INTO frames(video_id,frame_number,timestamp_seconds) VALUES (1, 6, 0.2)"
            )
            repo.connection.execute(
                "INSERT INTO detections(frame_id,detected_label,confidence,x1,y1,x2,y2,review_status) VALUES (1,'bird',0.9,0,0,10,10,'accepted')"
            )
            repo.connection.execute(
                "INSERT INTO detections(frame_id,detected_label,confidence,x1,y1,x2,y2,review_status) VALUES (2,'bird',0.8,0,0,10,10,'unreviewed')"
            )
            repo.connection.execute(
                "INSERT INTO reviews(detection_id,reviewer,action) VALUES (1,'tester','confirmed')"
            )

        video_id, complete, resume_frame = repo.register_video(
            video_path,
            30.0,
            100,
            force_rescan=True,
            preserve_confirmed=True,
        )

        assert video_id == 1
        assert complete is False
        assert resume_frame == 0
        detections = repo.connection.execute(
            "SELECT id,review_status FROM detections ORDER BY id"
        ).fetchall()
        assert [tuple(row) for row in detections] == [(1, "accepted")]
        assert repo.connection.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 1
        assert repo.connection.execute("SELECT COUNT(*) FROM frames").fetchone()[0] == 1
        status = repo.connection.execute(
            "SELECT status,last_frame_scanned FROM videos WHERE id=1"
        ).fetchone()
        assert tuple(status) == ("processing", 0)
    finally:
        repo.close()


def test_auto_group_untracked_detections_groups_classified_birds():
    connection = sqlite3.connect(':memory:')
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.executescript('''
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES ('/tmp/video.mp4', 0, 0, 30.0, 3, 0.1, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 2, 0.066);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (1, 'bird', 0.88, 0, 0, 10, 10, 'accepted', %d);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, review_status, species_id) VALUES (2, 'bird', 0.86, 0, 0, 10, 10, 'accepted', %d);
    ''' % (species_id, species_id))

    repo = RegistryRepository(Path(':memory:'))
    repo.connection = connection
    try:
        results = repo.auto_group_untracked_detections(birds_only=True)
        assert len(results) == 1
        assert results[0][0] == 'Australian Magpie'
        assert results[0][2] == 2

        animal_ids = repo.connection.execute("SELECT DISTINCT animal_id FROM detections WHERE species_id=?", (species_id,)).fetchall()
        assert len(animal_ids) == 1
        auto_name = repo.connection.execute("SELECT name FROM animals WHERE id=?", (animal_ids[0][0],)).fetchone()[0]
        assert auto_name == 'Australian Magpie Auto Group'
    finally:
        repo.close()


def test_next_available_animal_code_avoids_codes_from_other_species():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    migrate(connection)
    magpie_id = connection.execute(
        "SELECT id FROM species WHERE common_name='Australian Magpie'"
    ).fetchone()[0]
    dog_id = connection.execute("SELECT id FROM species WHERE common_name='Dog'").fetchone()[0]
    connection.execute(
        "INSERT INTO animals (species_id,name) VALUES (?, 'AMAG-0001')",
        (dog_id,),
    )

    repo = RegistryRepository(Path(":memory:"))
    repo.connection = connection
    try:
        columns = [row["name"] for row in repo.connection.execute("PRAGMA table_info(animals)").fetchall()]
        assert repo._next_available_animal_code(magpie_id, "AMAG", columns) == "AMAG-0002"
    finally:
        repo.close()


def test_sync_reference_folder_reuses_existing_species_id():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        known_species_root = root / "known_species"
        magpie_root = known_species_root / "Australian Magpie"
        magpie_root.mkdir(parents=True)
        image_path = magpie_root / "example.jpg"
        image_path.write_bytes(b"fake-image")

        repo = RegistryRepository(root / "animal_ai.db")
        try:
            species_id = repo.connection.execute(
                "SELECT id FROM species WHERE common_name='Australian Magpie'"
            ).fetchone()[0]

            synced = repo.sync_reference_folder(known_species_root)

            reference = repo.connection.execute(
                "SELECT species_id FROM reference_images WHERE image_path=?",
                (str(image_path.resolve()),),
            ).fetchone()
            assert synced == 1
            assert int(reference["species_id"]) == int(species_id)
        finally:
            repo.close()


def test_merge_animals_records_learning_history():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.execute("INSERT INTO animals (species_id,name) VALUES (?, 'AMAG-0001')", (species_id,))
    connection.execute("INSERT INTO animals (species_id,name) VALUES (?, 'AMAG-0002')", (species_id,))
    connection.executescript("""
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status)
        VALUES ('/tmp/video.mp4', 0, 0, 30.0, 2, 0.1, 'complete');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033);
    """)
    connection.execute(
        """
        INSERT INTO detections
        (frame_id, detected_label, confidence, x1, y1, x2, y2, animal_id, species_id, review_status)
        VALUES (1, 'bird', 0.90, 0, 0, 10, 10, 2, ?, 'accepted')
        """,
        (species_id,),
    )

    repo = RegistryRepository(Path(":memory:"))
    repo.connection = connection
    try:
        moved = repo.merge_animals(1, 2, match_score=0.996, method="manual")
        history = repo.animal_merge_history()

        assert moved == 1
        assert history[0]["kept_name"] == "AMAG-0001"
        assert history[0]["merged_name"] == "AMAG-0002"
        assert history[0]["method"] == "manual"
        assert history[0]["match_score"] == 0.996
        assert history[0]["moved_detections"] == 1
    finally:
        repo.close()


def test_mark_animals_different_normalizes_pair_once():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    migrate(connection)
    species_id = connection.execute("SELECT id FROM species WHERE common_name='Australian Magpie'").fetchone()[0]
    connection.execute("INSERT INTO animals (species_id,name) VALUES (?, 'AMAG-0001')", (species_id,))
    connection.execute("INSERT INTO animals (species_id,name) VALUES (?, 'AMAG-0002')", (species_id,))

    repo = RegistryRepository(Path(":memory:"))
    repo.connection = connection
    try:
        repo.mark_animals_different(2, 1)
        repo.mark_animals_different(1, 2)

        pairs = repo.animal_comparison_decision_pairs()
        count = connection.execute("SELECT COUNT(*) FROM animal_comparison_decisions").fetchone()[0]

        assert pairs == {(1, 2)}
        assert count == 1
    finally:
        repo.close()


def test_source_path_identifies_australian_magpie_and_assigns_unique_visit_ids():
    connection = sqlite3.connect(":memory:")
    connection.row_factory = sqlite3.Row
    migrate(connection)
    connection.executescript("""
        INSERT INTO videos (path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status)
        VALUES ('/trailcam/Australian Magpie/morning.avi', 0, 0, 30.0, 1000, 33.3, 'processing');
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 10, 0.333);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 30, 1.000);
        INSERT INTO frames (video_id, frame_number, timestamp_seconds) VALUES (1, 300, 10.000);
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, crop_path, review_status)
        VALUES (1, 'bird', 0.90, 0, 0, 10, 10, '/output/bird/one.jpg', 'unreviewed');
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, crop_path, review_status)
        VALUES (2, 'bird', 0.88, 0, 0, 10, 10, '/output/bird/two.jpg', 'unreviewed');
        INSERT INTO detections (frame_id, detected_label, confidence, x1, y1, x2, y2, crop_path, review_status)
        VALUES (3, 'bird', 0.87, 0, 0, 10, 10, '/output/bird/three.jpg', 'unreviewed');
    """)

    repo = RegistryRepository(Path(":memory:"))
    repo.connection = connection
    try:
        assigned = repo.assign_species_from_source_paths()
        identified = repo.auto_identify_species_visits(frame_window=120)

        assert assigned == 3
        assert [item[2] for item in identified] == [2, 1]
        animals = repo.known_animals()
        assert [animal["name"] for animal in animals] == ["AMAG-0001", "AMAG-0002"]
        assert [animal["visits"] for animal in animals] == [2, 1]
    finally:
        repo.close()


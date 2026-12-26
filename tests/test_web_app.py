import sqlite3
import tempfile
from pathlib import Path

from animal_ai.config import AppConfig, DetectionSettings, Paths, ScanFilter, load_config
from animal_ai.storage.schema import migrate
from animal_ai.web.app import _fast_scan_config, create_app


def test_review_endpoint_returns_clear_error_for_invalid_confirmed_detection():
    app = create_app(load_config("configs/development.yaml"))
    app.testing = True

    with app.test_client() as client:
        response = client.post(
            "/api/detections/1/review",
            json={"accepted": True, "species_id": None, "reviewer": "tester"},
        )

    assert response.status_code == 400
    assert response.get_json()["error"] == "A confirmed detection needs a species"


def test_review_endpoint_returns_clear_error_for_invalid_animal_id():
    app = create_app(load_config("configs/development.yaml"))
    app.testing = True

    with app.test_client() as client:
        response = client.post(
            "/api/detections/1/review",
            json={"accepted": True, "species_id": 1, "reviewer": "tester", "animal_id": "not-a-number"},
        )

    assert response.status_code == 400
    assert response.get_json()["error"]


def test_optional_text_returns_none_for_null_values():
    from animal_ai.web.app import _optional_text

    assert _optional_text(None) is None
    assert _optional_text("") is None
    assert _optional_text("  ") is None
    assert _optional_text(" Fred ") == "Fred"


def test_accepted_review_copies_crop_into_known_species_folder():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        database_path = root / "animal_ai.db"
        known_species_root = root / "known_species"
        output_root = root / "output"
        crop_path = output_root / "detections" / "bird" / "sample.jpg"
        crop_path.parent.mkdir(parents=True, exist_ok=True)
        crop_path.write_bytes(b"fake-image")

        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        migrate(connection)
        species_id = connection.execute(
            "SELECT id FROM species WHERE common_name='Australian Magpie'"
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO videos(path, size_bytes, modified_ns, fps, frame_count, duration_seconds, status) VALUES (?, 0, 0, 30.0, 1, 0.033, 'processing')",
            (str(root / "video.mp4"),),
        )
        connection.execute("INSERT INTO frames(video_id, frame_number, timestamp_seconds) VALUES (1, 1, 0.033)")
        connection.execute(
            "INSERT INTO detections(frame_id, detected_label, confidence, x1, y1, x2, y2, crop_path, review_status) VALUES (1, 'bird', 0.8, 0, 0, 10, 10, ?, 'unreviewed')",
            (str(crop_path),),
        )
        connection.commit()
        connection.close()

        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({'.mp4'}),
            paths=Paths(database=database_path, output_root=output_root, known_species_root=known_species_root, model=root / 'model.pt'),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True

        with app.test_client() as client:
            response = client.post(
                "/api/detections/1/review",
                json={"accepted": True, "species_id": species_id, "reviewer": "tester"},
            )

        assert response.status_code == 200
        exported = known_species_root / "Australian Magpie" / f"reviewed_1_{crop_path.name}"
        assert exported.is_file()


def test_queue_adds_suggested_species_for_strong_identity_match():
    from animal_ai.web.app import _annotate_suggested_species

    item = {"id": 42, "detected_label": "cat", "confidence": 0.72}
    _annotate_suggested_species(
        item,
        {
            "animal_id": 7,
            "name": "AMAG-0007",
            "species_id": 1,
            "species_name": "Australian Magpie",
            "score": 0.97,
        },
    )

    assert item["suggested_species_id"] == 1
    assert item["suggested_species_name"] == "Australian Magpie"


def test_queue_does_not_add_suggested_species_for_weak_identity_match():
    from animal_ai.web.app import _annotate_suggested_species

    item = {"id": 42, "detected_label": "cat", "confidence": 0.72}
    _annotate_suggested_species(
        item,
        {
            "animal_id": 7,
            "name": "AMAG-0007",
            "species_id": 1,
            "species_name": "Australian Magpie",
            "score": 0.87,
        },
    )

    assert "suggested_species_id" not in item
    assert "suggested_species_name" not in item


def test_batch_identity_endpoint_rejects_invalid_threshold():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=root / "animal_ai.db",
                output_root=root / "output",
                known_species_root=root / "known_species",
                model=root / "model.pt",
            ),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True

        with app.test_client() as client:
            response = client.post(
                "/api/review/auto-accept-identities",
                json={"threshold": "not-a-number"},
            )

        assert response.status_code == 400
        assert response.get_json()["error"] == "Threshold, min_margin, and limit must be numeric"


def test_fix_detector_mistakes_endpoint_rejects_invalid_threshold():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=root / "animal_ai.db",
                output_root=root / "output",
                known_species_root=root / "known_species",
                model=root / "model.pt",
            ),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True

        with app.test_client() as client:
            response = client.post(
                "/api/review/fix-detector-mistakes",
                json={"threshold": "not-a-number"},
            )

        assert response.status_code == 400
        assert response.get_json()["error"] == "Threshold, min_margin, and limit must be numeric"


def test_learning_status_endpoint_reports_examples():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        known_species = root / "known_species"
        (known_species / "Australian Magpie").mkdir(parents=True)
        (known_species / "Australian Magpie" / "one.jpg").write_bytes(b"fake")
        (known_species / "Australian Magpie" / "two.jpg").write_bytes(b"fake")
        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=root / "animal_ai.db",
                output_root=root / "output",
                known_species_root=known_species,
                model=root / "model.pt",
            ),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True

        with app.test_client() as client:
            response = client.get("/api/learning/status")

        assert response.status_code == 200
        body = response.get_json()
        assert body["total_examples"] == 2
        assert body["ready_species"] == {"Australian Magpie": 2}


def test_prepare_learning_dataset_endpoint_reports_not_enough_species():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        known_species = root / "known_species"
        (known_species / "Australian Magpie").mkdir(parents=True)
        (known_species / "Australian Magpie" / "one.jpg").write_bytes(b"fake")
        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=root / "animal_ai.db",
                output_root=root / "output",
                known_species_root=known_species,
                model=root / "model.pt",
            ),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True

        with app.test_client() as client:
            response = client.post("/api/learning/prepare-dataset", json={"min_images": 2})

        assert response.status_code == 400
        assert "No species" in response.get_json()["error"]


def test_scan_endpoint_accepts_full_rescan_and_fast_scan_flags():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        config = AppConfig(
            root=root,
            input_roots=(root / "missing",),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=root / "animal_ai.db",
                output_root=root / "output",
                known_species_root=root / "known_species",
                model=root / "model.pt",
            ),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True
        calls = []

        class FakeScanService:
            def start(self, full_rescan=False, fast_scan=False):
                calls.append((full_rescan, fast_scan))
                return True

        app.config["SCAN_SERVICE"] = FakeScanService()

        with app.test_client() as client:
            response = client.post("/api/scan", json={"full_rescan": True, "fast_scan": True})

        assert response.status_code == 202
        assert response.get_json()["full_rescan"] is True
        assert response.get_json()["fast_scan"] is True
        assert calls == [(True, True)]


def test_status_removes_stale_scan_lock():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        database_path = root / "animal_ai.db"
        database_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = database_path.with_name("scan.lock")
        lock_path.write_text("99999999", encoding="utf-8")
        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=database_path,
                output_root=root / "output",
                known_species_root=root / "known_species",
                model=root / "model.pt",
            ),
            detection=DetectionSettings(),
            scan_filter=ScanFilter(),
        )
        app = create_app(config)
        app.testing = True

        with app.test_client() as client:
            response = client.get("/api/status")

        assert response.status_code == 200
        assert response.get_json()["scanning"] is False
        assert not lock_path.exists()


def test_fast_scan_config_uses_lighter_detection_settings():
    with tempfile.TemporaryDirectory() as temp_dir:
        root = Path(temp_dir)
        config = AppConfig(
            root=root,
            input_roots=(root,),
            video_extensions=frozenset({".mp4"}),
            paths=Paths(
                database=root / "animal_ai.db",
                output_root=root / "output",
                known_species_root=root / "known_species",
                model=root / "model.pt",
            ),
            detection=DetectionSettings(image_size=640, frame_stride=3, batch_size=4),
            scan_filter=ScanFilter(),
        )

        fast_config = _fast_scan_config(config)

    assert fast_config.detection.image_size == 480
    assert fast_config.detection.frame_stride == 15
    assert fast_config.detection.batch_size == 6


def test_identity_acceptance_summary_groups_by_animal_id():
    from animal_ai.web.app import _identity_acceptance_summary

    summary = _identity_acceptance_summary(
        [
            {"animal_name": "AMAG-0001", "animal_id": 1},
            {"animal_name": "AMAG-0001", "animal_id": 1},
            {"animal_name": "RWAT-0002", "animal_id": 2},
        ]
    )

    assert summary == "AMAG-0001 x2, RWAT-0002 x1"


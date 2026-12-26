from animal_ai.config import AppConfig, DetectionSettings, Paths, ScanFilter
from animal_ai.species_learning import (
    learning_readiness,
    load_class_names,
    prepare_species_dataset,
    species_prediction_decision,
)


def test_species_prediction_rejects_low_margin_prediction():
    top_index, confidence, margin = species_prediction_decision(
        [0.72, 0.66, 0.03],
        min_confidence=0.65,
        min_margin=0.15,
    )

    assert top_index is None
    assert confidence == 0.72
    assert round(margin, 2) == 0.06


def test_species_prediction_accepts_clear_high_confidence_prediction():
    top_index, confidence, margin = species_prediction_decision(
        [0.82, 0.51, 0.08],
        min_confidence=0.65,
        min_margin=0.15,
    )

    assert top_index == 0
    assert confidence == 0.82
    assert round(margin, 2) == 0.31


def test_species_prediction_rejects_low_confidence_even_with_good_margin():
    top_index, confidence, margin = species_prediction_decision(
        [0.60, 0.20, 0.05],
        min_confidence=0.65,
        min_margin=0.15,
    )

    assert top_index is None
    assert confidence == 0.60
    assert round(margin, 2) == 0.40


def test_learning_readiness_reports_trainable_species(tmp_path):
    known_species = tmp_path / "known_species"
    (known_species / "Australian Magpie").mkdir(parents=True)
    (known_species / "Red Wattlebird").mkdir()
    (known_species / "Unknown Bird").mkdir()
    (known_species / "_needs_review" / "Barn Owl").mkdir(parents=True)
    (known_species / "Australian Magpie" / "one.jpg").write_bytes(b"fake")
    (known_species / "Australian Magpie" / "two.jpg").write_bytes(b"fake")
    (known_species / "Red Wattlebird" / "one.jpg").write_bytes(b"fake")
    (known_species / "Unknown Bird" / "one.jpg").write_bytes(b"fake")
    (known_species / "Unknown Bird" / "two.jpg").write_bytes(b"fake")
    (known_species / "_needs_review" / "Barn Owl" / "wrong.jpg").write_bytes(b"fake")
    config = AppConfig(
        root=tmp_path,
        input_roots=(tmp_path,),
        video_extensions=frozenset({".mp4"}),
        paths=Paths(
            database=tmp_path / "animal_ai.db",
            output_root=tmp_path / "output",
            known_species_root=known_species,
            model=tmp_path / "model.pt",
        ),
        detection=DetectionSettings(),
        scan_filter=ScanFilter(),
    )

    status = learning_readiness(config, min_images=2)

    assert status["total_examples"] == 3
    assert status["ready_species"] == {"Australian Magpie": 2}
    assert "Unknown Bird" not in status["ready_species"]
    assert "Barn Owl" not in status["species"]
    assert status["needs_more"]["Red Wattlebird"]["needed"] == 1
    assert status["can_train"] is False


def test_prepare_species_dataset_uses_named_class_folders(tmp_path):
    known_species = tmp_path / "known_species"
    for species in ("Australian Magpie", "Pied Currawong"):
        species_root = known_species / species
        species_root.mkdir(parents=True)
        (species_root / "one.jpg").write_bytes(b"fake")
        (species_root / "two.jpg").write_bytes(b"fake")

    summary = prepare_species_dataset(known_species, tmp_path / "dataset", min_images=2)

    assert summary == {"Australian Magpie": 2, "Pied Currawong": 2}
    assert (tmp_path / "dataset" / "train" / "Australian_Magpie").is_dir()
    assert (tmp_path / "dataset" / "train" / "Pied_Currawong").is_dir()


def test_load_class_names_prefers_dataset_yaml_names(tmp_path):
    dataset = tmp_path / "dataset"
    dataset.mkdir()
    (dataset / "data.yaml").write_text(
        "names:\n  0: Australian Magpie\n  1: Pied Currawong\n",
        encoding="utf-8",
    )

    class FakeModel:
        names = {0: "Australian_Magpie", 1: "Pied_Currawong"}

    assert load_class_names(FakeModel(), dataset) == {
        0: "Australian Magpie",
        1: "Pied Currawong",
    }


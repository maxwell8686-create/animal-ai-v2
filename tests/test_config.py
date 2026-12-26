from animal_ai.config import load_config


def test_development_config_is_isolated():
    config = load_config("configs/development.yaml")
    assert config.paths.database.name == "animal_ai.db"
    assert all("AnimalAI" not in str(root) for root in config.input_roots)


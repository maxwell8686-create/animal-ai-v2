from animal_ai.config import load_config
from animal_ai.storage.repository import RegistryRepository

cfg = load_config('configs/development.yaml')
repo = RegistryRepository(cfg.paths.database)
try:
    animals = repo.known_animals()
    if not animals:
        print('No animals')
    else:
        aid = animals[0]['id']
        print('Fetching recent for animal', aid)
        items = repo.animal_recent_detections(aid)
        print('Recent items:', items[:3])
finally:
    repo.close()


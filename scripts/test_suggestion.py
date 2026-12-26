from animal_ai.config import load_config
from animal_ai.storage.repository import RegistryRepository

cfg = load_config('configs/development.yaml')
repo = RegistryRepository(cfg.paths.database)
try:
    row = repo.connection.execute('SELECT id FROM detections LIMIT 1').fetchone()
    if not row:
        print('No detections found')
    else:
        det_id = row[0]
        print('Testing suggestion for detection', det_id)
        s = repo.find_best_animal_for_detection(det_id)
        print('Suggestion:', s)
finally:
    repo.close()


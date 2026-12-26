# Animal AI v2

Independent, species-agnostic wildlife-video processing project. It is intentionally separate from the legacy `C:\AnimalAI` system.

## Pipeline

`discover videos -> decode sampled frames -> YOLO detection -> saved crops + SQLite observations -> human review`

Later stages will classify species, estimate traits (age/sex), and match observations to individual animals. Model outputs are stored as estimates with confidence and review status.

## Quick start

```powershell
cd 'C:\Animal ai v2'
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev]'
.\.venv\Scripts\python.exe -m animal_ai.cli download-model
.\.venv\Scripts\python.exe -m animal_ai.cli init-db
.\.venv\Scripts\python.exe -m animal_ai.cli serve --config configs\development.yaml
```

Open `http://127.0.0.1:5050` and use **Start scan**. Set `input_roots` in the configuration to the video folders to scan. The default configuration deliberately points only to this new project's `data\incoming` folder.

The commands above intentionally do not require PowerShell activation. If you prefer activation, run `Set-ExecutionPolicy -Scope Process Bypass` first; it affects only the current PowerShell window.

Place your human-confirmed examples in `data\known_species\<species name>\`. The dashboard displays those images beside each crop. YOLO only proposes broad labels such as `bird`, `cat`, and `dog`; the human review action is the authoritative species decision. A confirmed crop can also be added to its selected known-species folder from the dashboard.

## Hybrid learning workflow

### Option A: Reference image repository

Place human-confirmed species examples in `data/known_species/<Species Name>/`.
The dashboard already displays these images beside each crop, and they can be used as lookup examples.

### Option B: YOLO fine-tuning

Use this repository's script to build a YOLO dataset from `data/known_species` and train a custom species classifier.

1. Prepare the dataset:
```powershell
.\.venv\Scripts\python.exe scripts\prepare_species_dataset.py --source data/known_species --output data/species_classification
```

2. Train a fine-tuned model:
```powershell
.\.venv\Scripts\python.exe scripts\train_yolo_model.py --data data/species_classification --model yolov8n-cls.pt --output models/species_yolov8n-cls.pt --epochs 20 --batch 16
```

3. Classify the birds you already detected and write species IDs back into the database:
```powershell
.\.venv\Scripts\python.exe scripts\classify_existing_birds.py --config configs/development.yaml --model models/species_yolov8n-cls.pt
```

4. Export human-confirmed detections back into `data/known_species` so future training uses reviewed crops:
```powershell
.\.venv\Scripts\python.exe scripts\export_confirmed_detections.py --config configs/development.yaml
```

5. Auto-create tracked animal groups for species-sorted detections that do not yet belong to any animal:
```powershell
.\.venv\Scripts\python.exe scripts\auto_create_tracked_animals.py --config configs/development.yaml

Improvements made (local changes):
- Dataset preparation: added optional class balancing and lightweight augmentation when preparing species datasets. Use scripts/prepare_species_dataset.py --balance --augment --augment-count N to create an oversampled/augmented training set.
- Embeddings: configurable backbone for embedding generation via ANIMAL_AI_EMBEDDING_BACKBONE (resnet18, resnet50, efficientnet_b0). Embeddings code at src/animal_ai/embeddings.py.
- Track-level aggregation: repository methods to aggregate species votes per animal (aggregate_species_for_animal, aggregate_all_animals_species).
- Evaluation: added utilities at src/animal_ai/evaluate.py for per-class classification metrics and retrieval mAP.

These changes aim to improve identification quality by better training data balance, simple augmentation, and stronger embeddings for re-identification.
```

6. Point the app to the new model by editing `configs/development.yaml`:
```yaml
paths:
  model: models/species_yolov8n.pt
```

### Recommended workflow

- Save every confirmed example to `data/known_species/`.
- Periodically re-run fine-tuning to improve automatic species classification.
- Keep the old model around; if the new model makes bad predictions, revert `paths.model` to `models/yolov8n.pt`.

## Notes

- The current pipeline uses broad YOLO labels (`bird`, `cat`, `dog`, `possum`) for detection.
- Hybrid training will help the system learn species-specific patterns from your confirmed species examples.
- More training images and diverse examples will make the model much stronger.


## Local Magpie database

The Magpies dashboard uses SQLite at `data/animal_ai.db`. Runtime database files, original footage, generated crops, and training caches are local data and are not tracked in this source repository. Create a fresh database with `python -m animal_ai.cli init-db`.


from pathlib import Path
import torch
from animal_ai.species_learning import train_species_model

candidates = [Path('data/species_classification'), Path('data/species_classification_v2'), Path('data/tmp_species_dataset')]
dataset = None
for p in candidates:
	if p.exists():
		dataset = p
		break
if dataset is None:
	print('No classification dataset found in candidates; aborting small training test')
	raise SystemExit(1)

print('Using dataset:', dataset)
try:
	model_path = train_species_model(dataset, 'yolov8n-cls.pt', Path('models/tmp_species_gpu_test.pt'), epochs=1, batch=4, image_size=128, device='auto', augment=False)
	print('train_species_model returned model path:', model_path)
except Exception as e:
	print('Training call raised exception:', e)

# report CUDA memory
try:
	if torch.cuda.is_available():
		print('torch.cuda.memory_allocated(0):', torch.cuda.memory_allocated(0))
		print('torch.cuda.max_memory_allocated(0):', torch.cuda.max_memory_allocated(0))
	else:
		print('CUDA not available to PyTorch in this environment')
except Exception as e:
	print('Error querying CUDA memory:', e)


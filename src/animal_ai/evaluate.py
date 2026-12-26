from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import torch

from animal_ai.species_learning import load_class_names, species_prediction_decision
from animal_ai.embeddings import image_path_to_embedding, cosine
from ultralytics import YOLO


def _iter_test_images(dataset_root: Path) -> List[Tuple[Path, str]]:
	test_root = dataset_root / "test"
	items: List[Tuple[Path, str]] = []
	if not test_root.exists():
		return items
	for class_dir in sorted(p for p in test_root.iterdir() if p.is_dir()):
		label = class_dir.name
		for img in sorted(p for p in class_dir.iterdir() if p.is_file()):
			items.append((img, label))
	return items


def evaluate_classification(dataset_root: Path, model_path: Path, device: str = "cpu") -> Dict[str, object]:
	model = YOLO(str(model_path))
	class_names = load_class_names(model, dataset_root)
	name_to_index = {v: k for k, v in class_names.items()}
	items = _iter_test_images(dataset_root)
	stats: Dict[str, Dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
	total = 0
	for img_path, true_label in items:
		total += 1
		results = model.predict(source=str(img_path), device=device, verbose=False)
		if not results or results[0].probs is None:
			# treat as unclassified -> false negative for true_label
			stats[true_label]["fn"] += 1
			continue
		probs = results[0].probs
		confidences = [float(v) for v in probs.data.detach().cpu().tolist()]
		pred_index, _, _ = species_prediction_decision(confidences, min_confidence=0.0, min_margin=0.0)
		pred_label = class_names.get(pred_index, None) if pred_index is not None else None
		if pred_label == true_label:
			stats[true_label]["tp"] += 1
		else:
			stats[true_label]["fn"] += 1
			if pred_label is not None:
				stats[pred_label]["fp"] += 1

	# compute per-class precision/recall/f1
	report: Dict[str, object] = {}
	for label, counts in stats.items():
		tp = counts["tp"]
		fp = counts["fp"]
		fn = counts["fn"]
		precision = tp / (tp + fp) if tp + fp > 0 else 0.0
		recall = tp / (tp + fn) if tp + fn > 0 else 0.0
		f1 = 2 * precision * recall / (precision + recall) if precision + recall > 0 else 0.0
		report[label] = {"precision": precision, "recall": recall, "f1": f1, "tp": tp, "fp": fp, "fn": fn}
	overall_acc = sum(v["tp"] for v in stats.values()) / total if total > 0 else 0.0
	return {"total": total, "accuracy": overall_acc, "per_class": report}


def mean_average_precision_retrieval(dataset_root: Path, device: str = "cpu") -> float:
	items = _iter_test_images(dataset_root)
	if not items:
		return 0.0
	embeddings = []
	labels = []
	dev = torch.device(device)
	for img_path, label in items:
		vec = image_path_to_embedding(img_path, device=dev)
		if vec is None:
			continue
		embeddings.append(vec)
		labels.append(label)
	if len(embeddings) < 2:
		return 0.0
	E = np.stack(embeddings, axis=0)
	# compute pairwise cosine similarity
	sims = E @ E.T
	aps = []
	for i in range(len(labels)):
		# exclude self
		scores = sims[i]
		order = np.argsort(-scores)
		true_label = labels[i]
		# compute precision at ranks where label matches
		relevant = [1 if labels[j] == true_label and j != i else 0 for j in order]
		# remove self from ranks
		relevant = [r for idx, r in zip(order, relevant) if idx != i]
		if sum(relevant) == 0:
			aps.append(0.0)
			continue
		cum = 0
		precisions = []
		for k, r in enumerate(relevant, start=1):
			if r:
				cum += 1
				precisions.append(cum / k)
		aps.append(sum(precisions) / len(precisions) if precisions else 0.0)
	return float(np.mean(aps))


from __future__ import annotations

import sqlite3
from pathlib import Path

import cv2
import numpy as np
import torch
import torchvision.transforms as T
import os
from torchvision.models import ResNet18_Weights, resnet18
try:
    from torchvision.models import resnet50, ResNet50_Weights
except Exception:
    resnet50 = None
    ResNet50_Weights = None
try:
    from torchvision.models import efficientnet_b0, EfficientNet_B0_Weights
except Exception:
    efficientnet_b0 = None
    EfficientNet_B0_Weights = None

from animal_ai.config import AppConfig
from animal_ai.storage.schema import migrate

_model = None
_transform = T.Compose([
    T.ToPILImage(),
    T.Resize((224, 224)),
    T.ToTensor(),
    T.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
])


def _get_model(device: torch.device | None = None):
    global _model
    if device is None:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    if _model is None:
        backbone = os.environ.get("ANIMAL_AI_EMBEDDING_BACKBONE", "resnet18").lower()
        if backbone == "resnet50" and resnet50 is not None and ResNet50_Weights is not None:
            model = resnet50(weights=ResNet50_Weights.IMAGENET1K_V2)
        elif backbone.startswith("efficient") and efficientnet_b0 is not None and EfficientNet_B0_Weights is not None:
            model = efficientnet_b0(weights=EfficientNet_B0_Weights.IMAGENET1K_V1)
        else:
            model = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1)
        # remove final fc / classifier
        modules = list(model.children())[:-1]
        model = torch.nn.Sequential(*modules)
        model.eval()
        model.to(device)
        _model = model
    return _model


def image_path_to_embedding(path: Path, device: torch.device | None = None) -> np.ndarray | None:
    img = cv2.imread(str(path))
    if img is None:
        return None
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    tensor = _transform(img)
    tensor = tensor.unsqueeze(0)
    if device is None:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = _get_model(device)
    with torch.no_grad():
        out = model(tensor.to(device))
    vec = out.squeeze().cpu().numpy()
    # flatten and normalize
    vec = vec.reshape(-1).astype('float32')
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec = vec / norm
    return vec


def vector_to_blob(vec: np.ndarray) -> bytes:
    return vec.tobytes()


def blob_to_vector(blob: bytes, dtype=np.float32) -> np.ndarray:
    arr = np.frombuffer(blob, dtype=dtype)
    return arr


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    # both expected normalized
    return float(np.dot(a, b))


def backfill_embeddings(config: AppConfig, limit: int | None = None) -> tuple[int, int]:
    connection = sqlite3.connect(config.paths.database, timeout=30.0)
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.row_factory = sqlite3.Row
    migrate(connection)

    sql = """
        SELECT d.id, d.crop_path
        FROM detections d
        LEFT JOIN detection_embeddings de ON de.detection_id=d.id
        WHERE d.crop_path IS NOT NULL AND de.id IS NULL
        ORDER BY d.id
    """
    params: tuple[object, ...] = ()
    if limit is not None:
        sql += " LIMIT ?"
        params = (limit,)
    rows = connection.execute(sql, params).fetchall()

    requested = config.detection.device
    device_name = "cuda" if requested == "auto" and torch.cuda.is_available() else requested
    if device_name == "cuda" and not torch.cuda.is_available():
        device_name = "cpu"
    device = torch.device(device_name)
    print(f"Embedding device: {device}")
    written = 0
    with connection:
        for row in rows:
            vector = image_path_to_embedding(Path(row["crop_path"]), device=device)
            if vector is None:
                continue
            connection.execute(
                "INSERT OR REPLACE INTO detection_embeddings(detection_id, vector) VALUES (?,?)",
                (int(row["id"]), vector_to_blob(vector)),
            )
            written += 1

    updated = rebuild_animal_embeddings(connection)
    connection.close()
    return written, updated


def rebuild_animal_embeddings(connection: sqlite3.Connection) -> int:
    animals = connection.execute("SELECT id FROM animals").fetchall()
    updated = 0
    with connection:
        for animal in animals:
            rows = connection.execute(
                """
                SELECT de.vector
                FROM detection_embeddings de
                JOIN detections d ON d.id=de.detection_id
                WHERE d.animal_id=?
                """,
                (int(animal["id"]),),
            ).fetchall()
            if not rows:
                continue
            vectors = [blob_to_vector(row["vector"]) for row in rows]
            centroid = np.mean(vectors, axis=0).astype("float32")
            norm = np.linalg.norm(centroid)
            if norm > 0:
                centroid = centroid / norm
            connection.execute(
                """
                INSERT INTO animal_embeddings(animal_id, vector)
                VALUES (?,?)
                ON CONFLICT(animal_id) DO UPDATE SET
                    vector=excluded.vector,
                    updated_at=CURRENT_TIMESTAMP
                """,
                (int(animal["id"]), vector_to_blob(centroid)),
            )
            updated += 1
    return updated


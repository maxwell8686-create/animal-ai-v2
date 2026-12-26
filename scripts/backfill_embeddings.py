from pathlib import Path
import sqlite3
import numpy as np
from animal_ai.config import load_config
from animal_ai.embeddings import image_path_to_embedding, vector_to_blob, blob_to_vector


def main():
    cfg = load_config('configs/development.yaml')
    db = cfg.paths.database
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Ensure embedding tables exist (for older DBs)
    cur.executescript(
        '''
        CREATE TABLE IF NOT EXISTS detection_embeddings
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            detection_id INTEGER NOT NULL REFERENCES detections(id) ON DELETE CASCADE UNIQUE,
            vector BLOB NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS animal_embeddings
        (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            animal_id INTEGER NOT NULL REFERENCES animals(id) ON DELETE CASCADE UNIQUE,
            vector BLOB NOT NULL,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        '''
    )

    # find detections with crops
    cur.execute("SELECT id, crop_path FROM detections WHERE crop_path IS NOT NULL")
    rows = cur.fetchall()
    print(f"Found {len(rows)} detections with crops to process")

    processed = 0
    for r in rows:
        det_id = r['id']
        crop = r['crop_path']
        # skip if embedding exists
        cur.execute("SELECT 1 FROM detection_embeddings WHERE detection_id=?", (det_id,))
        if cur.fetchone():
            processed += 1
            continue
        vec = image_path_to_embedding(Path(crop))
        if vec is None:
            continue
        blob = vector_to_blob(vec)
        cur.execute("INSERT INTO detection_embeddings(detection_id, vector) VALUES (?,?)", (det_id, blob))
        processed += 1
        if processed % 100 == 0:
            conn.commit()
            print(f"Processed {processed}/{len(rows)}")
    conn.commit()
    print(f"Embeddings written for {processed} detections")

    # Build per-animal centroid from detections that have animal_id
    cur.execute("SELECT id FROM animals")
    animals = [r[0] for r in cur.fetchall()]
    updated = 0
    for aid in animals:
        cur.execute(
            "SELECT de.vector FROM detection_embeddings de JOIN detections d ON d.id=de.detection_id WHERE d.animal_id=?",
            (aid,),
        )
        blobs = [row[0] for row in cur.fetchall()]
        if not blobs:
            continue
        vecs = [blob_to_vector(b) for b in blobs]
        centroid = np.mean(vecs, axis=0).astype('float32')
        # normalize
        norm = np.linalg.norm(centroid)
        if norm > 0:
            centroid = centroid / norm
        blob = vector_to_blob(centroid)
        # upsert into animal_embeddings
        cur.execute("SELECT id FROM animal_embeddings WHERE animal_id=?", (aid,))
        row = cur.fetchone()
        if row:
            cur.execute("UPDATE animal_embeddings SET vector=?, updated_at=CURRENT_TIMESTAMP WHERE animal_id=?", (blob, aid))
        else:
            cur.execute("INSERT INTO animal_embeddings(animal_id, vector) VALUES (?,?)", (aid, blob))
        updated += 1
        if updated % 100 == 0:
            conn.commit()
    conn.commit()
    print(f"Updated centroids for {updated} animals")
    conn.close()

if __name__ == '__main__':
    main()


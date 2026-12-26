from pathlib import Path
import sqlite3
import cv2
import numpy as np
from animal_ai.config import load_config
import time
import uuid


def hist_for_image(path: Path):
    img = cv2.imread(str(path))
    if img is None:
        return None
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [50, 60], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    return hist.flatten()


def chi2(a, b):
    # chi-square distance
    eps = 1e-10
    return 0.5 * np.sum(((a - b) ** 2) / (a + b + eps))


def main():
    cfg = load_config('configs/development.yaml')
    db_path = cfg.paths.database
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Inspect animals table for legacy columns (e.g. individual_code)
    cur.execute("PRAGMA table_info(animals)")
    animal_info = cur.fetchall()
    animal_columns = [row[1] for row in animal_info]
    has_individual_code = "individual_code" in animal_columns

    # Load existing animals and their example histograms (from detections assigned to them or ref images)
    animals = {}
    # For each animal, collect crop paths from detections
    cur.execute("SELECT id FROM animals")
    for row in cur.fetchall():
        aid = row[0]
        cur.execute("SELECT crop_path FROM detections WHERE animal_id=? AND crop_path IS NOT NULL", (aid,))
        paths = [r[0] for r in cur.fetchall() if r[0]]
        # also include reference images for species if available
        cur.execute("SELECT species_id FROM animals WHERE id=?", (aid,))
        sp = cur.fetchone()[0]
        if sp:
            cur.execute("SELECT image_path FROM reference_images WHERE species_id=?", (sp,))
            paths += [r[0] for r in cur.fetchall() if r[0]]
        hists = []
        for p in paths:
            h = hist_for_image(Path(p))
            if h is not None:
                hists.append(h)
        if hists:
            animals[aid] = np.mean(hists, axis=0)

    # Find unassigned detections with crops
    cur.execute("SELECT id,crop_path,species_id FROM detections WHERE animal_id IS NULL AND crop_path IS NOT NULL")
    rows = cur.fetchall()
    print(f"Found {len(rows)} unassigned detections with crops")

    updated = 0
    created_animals = 0
    for r in rows:
        det_id = r['id']
        crop = r['crop_path']
        species_id = r['species_id']
        hist = hist_for_image(Path(crop))
        if hist is None:
            continue
        best = None
        best_aid = None
        for aid, ah in animals.items():
            d = chi2(hist, ah)
            if best is None or d < best:
                best = d; best_aid = aid
        # threshold tuned empirically; 0.5 is conservative
        if best is not None and best < 0.6:
            # assign to existing animal
            cur.execute("UPDATE detections SET animal_id=? WHERE id=?", (best_aid, det_id))
            updated += 1
            # update animal histogram
            animals[best_aid] = (animals[best_aid] + hist) / 2.0
        else:
            # create new animal (use species if available else Unknown)
            if species_id is None:
                # find unknown species id
                cur.execute("SELECT id FROM species WHERE common_name='Unknown Animal'")
                sp = cur.fetchone()
                species_id = sp[0] if sp else None
            # create new animal (respect legacy schemas)
            if has_individual_code:
                code = f"auto-{uuid.uuid4().hex[:8]}"
                cur.execute(
                    "INSERT INTO animals(species_id,name,individual_code) VALUES (?,?,?)",
                    (species_id, None, code),
                )
            else:
                cur.execute("INSERT INTO animals(species_id,name) VALUES (?,?)", (species_id, None))
            new_aid = cur.lastrowid
            cur.execute("UPDATE detections SET animal_id=? WHERE id=?", (new_aid, det_id))
            animals[new_aid] = hist
            created_animals += 1
        if det_id % 50 == 0:
            conn.commit()
    conn.commit()
    print(f"Assigned {updated} detections to existing animals, created {created_animals} new animals")
    conn.close()

if __name__ == '__main__':
    main()


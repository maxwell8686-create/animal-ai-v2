"""Transactional SQLite repository. The initial detector uses it from one thread."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from animal_ai.storage.schema import migrate


class RegistryRepository:
    def __init__(self, database_path: Path):
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(database_path, timeout=30.0)
        self.connection.execute("PRAGMA busy_timeout = 30000")
        self.connection.row_factory = sqlite3.Row
        migrate(self.connection)

    def close(self) -> None: self.connection.close()

    def _animal_trait_columns(self) -> list[str]:
        return [row["name"] for row in self.connection.execute("PRAGMA table_info(animal_traits)").fetchall()]

    def _animal_trait_value_expression(self, alias: str = "t") -> str:
        columns = set(self._animal_trait_columns())
        if "trait_value" in columns and "value" in columns:
            return f"COALESCE({alias}.trait_value, {alias}.value)"
        if "trait_value" in columns:
            return f"{alias}.trait_value"
        if "value" in columns:
            return f"{alias}.value"
        return "NULL"

    def _insert_animal_trait(self, animal_id: int, trait_name: str, trait_value: str) -> None:
        columns = self._animal_trait_columns()
        insert_cols = ["animal_id", "trait_name"]
        insert_values: list[object] = [animal_id, trait_name]
        if "trait_value" in columns:
            insert_cols.append("trait_value")
            insert_values.append(trait_value)
        if "value" in columns:
            insert_cols.append("value")
            insert_values.append(trait_value)
        if "source" in columns:
            insert_cols.append("source")
            insert_values.append("review")
        if "review_status" in columns:
            insert_cols.append("review_status")
            insert_values.append("accepted")
        placeholders = ",".join("?" for _ in insert_values)
        self.connection.execute(
            f"INSERT INTO animal_traits({','.join(insert_cols)}) VALUES ({placeholders})",
            tuple(insert_values),
        )

    def _next_available_animal_name(self, species_id: int, species_name: str, columns: list[str]) -> str:
        existing_names: set[str] = set()
        if "individual_code" in columns:
            rows = self.connection.execute(
                "SELECT individual_code FROM animals WHERE species_id=? AND individual_code IS NOT NULL",
                (species_id,),
            ).fetchall()
            existing_names.update(str(row[0]) for row in rows if row[0])
        elif "name" in columns:
            rows = self.connection.execute(
                "SELECT name FROM animals WHERE species_id=? AND name IS NOT NULL",
                (species_id,),
            ).fetchall()
            existing_names.update(str(row[0]) for row in rows if row[0])

        sequence = 1
        while True:
            candidate = f"{species_name} #{sequence}"
            if candidate not in existing_names:
                return candidate
            sequence += 1

    def _next_available_animal_code(self, species_id: int, prefix: str, columns: list[str]) -> str:
        existing_names: set[str] = set()
        name_column = "individual_code" if "individual_code" in columns else "name"
        rows = self.connection.execute(
            f"SELECT {name_column} FROM animals WHERE {name_column} IS NOT NULL",
        ).fetchall()
        existing_names.update(str(row[0]) for row in rows if row[0])

        sequence = 1
        while True:
            candidate = f"{prefix}-{sequence:04d}"
            if candidate not in existing_names:
                return candidate
            sequence += 1

    def _species_id_prefix(self, species_name: str) -> str:
        explicit = {
            "Australian Magpie": "AMAG",
            "Pied Currawong": "PCUR",
            "Red Wattlebird": "RWAT",
            "Unknown Bird": "UBIR",
        }
        if species_name in explicit:
            return explicit[species_name]
        words = [word for word in species_name.replace("-", " ").split() if word]
        prefix = "".join(word[0] for word in words).upper()[:4]
        return prefix if len(prefix) >= 2 else species_name[:4].upper()

    def species_id_by_name(self, species_name: str, animal_group: str = "unknown") -> int:
        normalized_name = species_name.strip()
        row = self.connection.execute(
            "SELECT id FROM species WHERE common_name=?",
            (normalized_name,),
        ).fetchone()
        if row:
            return int(row[0])
        with self.connection:
            cursor = self.connection.execute(
                "INSERT INTO species(common_name,animal_group) VALUES (?,?)",
                (normalized_name, animal_group),
            )
            return int(cursor.lastrowid)

    def _suggest_existing_animal_for_detection(self, detection_id: int, species_id: int, frame_window: int = 120) -> int | None:
        """Return an existing tracked animal for nearby same-species detections in the same video.

        This prevents over-counting one bird multiple times across adjacent frames.
        """
        row = self.connection.execute(
            """
            SELECT f.video_id, f.frame_number
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            WHERE d.id=?
            """,
            (detection_id,),
        ).fetchone()
        if not row:
            return None
        video_id = int(row["video_id"])
        frame_number = int(row["frame_number"])
        candidate = self.connection.execute(
            """
            SELECT d2.animal_id
            FROM detections d2
            JOIN frames f2 ON f2.id=d2.frame_id
            WHERE f2.video_id=?
              AND d2.species_id=?
              AND d2.animal_id IS NOT NULL
              AND ABS(f2.frame_number - ?) <= ?
            ORDER BY ABS(f2.frame_number - ?) ASC, d2.id DESC
            LIMIT 1
            """,
            (video_id, species_id, frame_number, frame_window, frame_number),
        ).fetchone()
        if not candidate or candidate[0] is None:
            return None
        return int(candidate[0])

    def clear_video_data(self, video_id: int, preserve_confirmed: bool = False) -> None:
        with self.connection:
            if preserve_confirmed:
                self.connection.execute(
                    """
                    DELETE FROM detections
                    WHERE id IN (
                        SELECT d.id
                        FROM detections d
                        JOIN frames f ON f.id=d.frame_id
                        WHERE f.video_id=? AND d.review_status!='accepted'
                    )
                    """,
                    (video_id,),
                )
                self.connection.execute(
                    """
                    DELETE FROM frames
                    WHERE video_id=?
                      AND id NOT IN (SELECT DISTINCT frame_id FROM detections)
                    """,
                    (video_id,),
                )
                return
            self.connection.execute("DELETE FROM frames WHERE video_id=?", (video_id,))

    def register_video(
        self,
        path: Path,
        fps: float,
        frame_count: int,
        force_rescan: bool = False,
        preserve_confirmed: bool = False,
    ) -> tuple[int, bool, int]:
        stat = path.stat(); row = self.connection.execute("SELECT id,size_bytes,modified_ns,status,last_frame_scanned FROM videos WHERE path=?", (str(path),)).fetchone()
        if row:
            if not force_rescan and row["status"] == "complete" and row["size_bytes"] == stat.st_size and row["modified_ns"] == stat.st_mtime_ns:
                return int(row["id"]), True, int(row["last_frame_scanned"] or 0)
            can_resume = (
                not force_rescan
                and
                row["size_bytes"] == stat.st_size
                and row["modified_ns"] == stat.st_mtime_ns
                and row["status"] in {"processing", "failed"}
                and int(row["last_frame_scanned"] or 0) > 0
            )
            if not can_resume:
                self.clear_video_data(row["id"], preserve_confirmed=preserve_confirmed)
            with self.connection:
                self.connection.execute(
                    "UPDATE videos SET size_bytes=?,modified_ns=?,fps=?,frame_count=?,duration_seconds=?,status='processing',error_message=NULL,processed_at=NULL,last_frame_scanned=CASE WHEN ? THEN last_frame_scanned ELSE 0 END WHERE id=?",
                    (stat.st_size, stat.st_mtime_ns, fps, frame_count, frame_count / fps if fps else None, 1 if can_resume else 0, row["id"]),
                )
            return int(row["id"]), False, int(row["last_frame_scanned"] or 0) if can_resume else 0
        with self.connection:
            cursor = self.connection.execute("INSERT INTO videos(path,size_bytes,modified_ns,fps,frame_count,duration_seconds,last_frame_scanned,status) VALUES (?,?,?,?,?,?,0, 'processing')", (str(path),stat.st_size,stat.st_mtime_ns,fps,frame_count,frame_count/fps if fps else None))
            return int(cursor.lastrowid), False, 0

    def update_video_progress(self, video_id: int, frame_number: int) -> None:
        with self.connection:
            self.connection.execute("UPDATE videos SET last_frame_scanned=?,processed_at=CURRENT_TIMESTAMP WHERE id=?", (frame_number, video_id))
    def record_detection(self, video_id: int, frame_number: int, timestamp_seconds: float | None, label: str, confidence: float, bbox: tuple[int,int,int,int], crop_path: str | None, model_name: str) -> None:
        with self.connection:
            self.connection.execute("INSERT OR IGNORE INTO frames(video_id,frame_number,timestamp_seconds) VALUES (?,?,?)", (video_id,frame_number,timestamp_seconds))
            frame_id = self.connection.execute("SELECT id FROM frames WHERE video_id=? AND frame_number=?", (video_id,frame_number)).fetchone()[0]
            self.connection.execute("INSERT INTO detections(frame_id,detected_label,confidence,x1,y1,x2,y2,crop_path,model_name) VALUES (?,?,?,?,?,?,?,?,?)", (frame_id,label,confidence,*bbox,crop_path,model_name))

    def is_video_complete(self, path: Path) -> bool:
        row = self.connection.execute("SELECT size_bytes, modified_ns, status FROM videos WHERE path=?", (str(path),)).fetchone()
        if not row:
            return False
        if row["status"] != "complete":
            return False
        stat = path.stat()
        return row["size_bytes"] == stat.st_size and row["modified_ns"] == stat.st_mtime_ns

    def finish_video(self, video_id: int, error: str | None = None, last_frame_scanned: int | None = None) -> None:
        with self.connection:
            self.connection.execute(
                "UPDATE videos SET status=?,error_message=?,processed_at=CURRENT_TIMESTAMP,last_frame_scanned=COALESCE(?,last_frame_scanned) WHERE id=?",
                ("failed" if error else "complete", error, last_frame_scanned, video_id),
            )

    def sync_reference_folder(self, root: Path) -> int:
        """Import folder names as human-defined species; no automatic identification occurs."""
        if not root.exists():
            return 0
        count = 0
        with self.connection:
            for species_dir in sorted(path for path in root.iterdir() if path.is_dir()):
                common_name = species_dir.name.replace("_", " ").replace("-", " ").strip()
                self.connection.execute(
                    "INSERT OR IGNORE INTO species(common_name,animal_group) VALUES (?,?)",
                    (common_name, "unknown"),
                )
                species_id = self.connection.execute(
                    "SELECT id FROM species WHERE common_name=?",
                    (common_name,),
                ).fetchone()[0]
                for image in species_dir.rglob("*"):
                    if image.is_file() and image.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                        self.connection.execute("INSERT OR IGNORE INTO reference_images(species_id,image_path) VALUES (?,?)", (species_id, str(image.resolve())))
                        count += 1
        return count

    def assign_species_from_source_paths(
        self,
        species_name: str = "Australian Magpie",
        aliases: tuple[str, ...] = ("australian magpie", "aust magpie", "aus magpie"),
        animal_group: str = "bird",
    ) -> int:
        """Assign species when a detection's source video or crop path names a known species."""
        species_id = self.species_id_by_name(species_name, animal_group)
        patterns = [f"%{alias.lower()}%" for alias in aliases if alias.strip()]
        if not patterns:
            return 0
        conditions = " OR ".join(
            ["LOWER(v.path) LIKE ? OR LOWER(COALESCE(d.crop_path, '')) LIKE ?" for _ in patterns]
        )
        params: list[object] = []
        for pattern in patterns:
            params.extend([pattern, pattern])
        with self.connection:
            return int(
                self.connection.execute(
                    f"""
                    UPDATE detections
                    SET species_id=?
                    WHERE id IN (
                        SELECT d.id
                        FROM detections d
                        JOIN frames f ON f.id=d.frame_id
                        JOIN videos v ON v.id=f.video_id
                        WHERE d.species_id IS NULL
                          AND d.detected_label='bird'
                          AND ({conditions})
                    )
                    """,
                    (species_id, *params),
                ).rowcount
            )

    def create_animal(self, species_id: int, name: str | None = None) -> int:
        with self.connection:
            columns = [row["name"] for row in self.connection.execute("PRAGMA table_info(animals)").fetchall()]
            if not name or not name.strip():
                species_name = self.connection.execute("SELECT common_name FROM species WHERE id=?", (species_id,)).fetchone()[0]
                name = self._next_available_animal_name(species_id, species_name, columns)
            normalized_name = name.strip()
            if "individual_code" in columns:
                existing_row = self.connection.execute(
                    "SELECT id, species_id FROM animals WHERE individual_code=?",
                    (normalized_name,),
                ).fetchone()
                if existing_row:
                    if int(existing_row["species_id"]) != species_id:
                        raise ValueError("That individual ID is already assigned to a different species")
                    return int(existing_row["id"])
            insert_cols = ["species_id"]
            insert_values = [species_id]
            if "individual_code" in columns:
                insert_cols.append("individual_code")
                insert_values.append(normalized_name)
            if "name" in columns:
                insert_cols.append("name")
                insert_values.append(normalized_name)
            placeholders = ",".join("?" for _ in insert_values)
            cursor = self.connection.execute(
                f"INSERT INTO animals({','.join(insert_cols)}) VALUES ({placeholders})",
                tuple(insert_values),
            )
            return int(cursor.lastrowid)

    def animals_for_species(self, species_id: int) -> list[dict]:
        columns = [row["name"] for row in self.connection.execute("PRAGMA table_info(animals)").fetchall()]
        name_expr = "COALESCE(a.name, a.individual_code)" if "individual_code" in columns else "a.name"
        rows = self.connection.execute(
            f"""SELECT a.id,{name_expr} AS name,COUNT(d.id) AS visits,MAX(d.created_at) AS last_seen
            FROM animals a
            LEFT JOIN detections d ON d.animal_id=a.id
            WHERE a.species_id=?
            GROUP BY a.id
            ORDER BY visits DESC, last_seen DESC""",
            (species_id,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "visits": int(row["visits"]),
                "last_seen": row["last_seen"],
            }
            for row in rows
        ]

    def aggregate_species_for_animal(self, animal_id: int, min_detections: int = 1) -> int | None:
        """Aggregate detections for a tracked animal and set the animal's species to the highest-scoring species.

        Score is the sum of confidences for detections assigned to that animal. If the top species
        has fewer than min_detections detections, no update is performed and None is returned.
        Returns the species_id when updated, otherwise None.
        """
        rows = self.connection.execute(
            """
            SELECT d.species_id AS species_id, COUNT(*) AS cnt, SUM(d.confidence) AS score
            FROM detections d
            WHERE d.animal_id=? AND d.species_id IS NOT NULL
            GROUP BY d.species_id
            ORDER BY score DESC, cnt DESC
            """,
            (animal_id,),
        ).fetchall()
        if not rows:
            return None
        top = rows[0]
        if int(top["cnt"]) < int(min_detections):
            return None
        species_id = int(top["species_id"])
        with self.connection:
            self.connection.execute("UPDATE animals SET species_id=? WHERE id=?", (species_id, animal_id))
        return species_id

    def aggregate_all_animals_species(self, min_detections: int = 1) -> int:
        """Run aggregation for all animals and return the count of animals updated."""
        rows = self.connection.execute("SELECT id FROM animals").fetchall()
        updated = 0
        for r in rows:
            animal_id = int(r["id"])
            try:
                if self.aggregate_species_for_animal(animal_id, min_detections=min_detections):
                    updated += 1
            except Exception:
                # Non-fatal for bulk run; continue to next animal
                continue
        return updated

    def known_animals(self) -> list[dict]:
        trait_value_expr = self._animal_trait_value_expression()
        columns = [row["name"] for row in self.connection.execute("PRAGMA table_info(animals)").fetchall()]
        name_expr = "COALESCE(a.name, a.individual_code)" if "individual_code" in columns else "a.name"
        rows = self.connection.execute(
            f"""SELECT a.id,{name_expr} AS name,a.species_id,s.common_name AS species_name,COUNT(DISTINCT d.id) AS visits,
            MIN(d.created_at) AS first_seen,MAX(d.created_at) AS last_seen,
            (
                SELECT d2.id
                FROM detections d2
                WHERE d2.animal_id=a.id AND d2.crop_path IS NOT NULL
                ORDER BY d2.created_at DESC
                LIMIT 1
            ) AS representative_detection_id,
            MAX(CASE WHEN t.trait_name='age' THEN {trait_value_expr} END) AS age,
            MAX(CASE WHEN t.trait_name='sex' THEN {trait_value_expr} END) AS sex
            FROM animals a
            JOIN species s ON s.id=a.species_id
            LEFT JOIN detections d ON d.animal_id=a.id
            LEFT JOIN animal_traits t ON t.animal_id=a.id
            GROUP BY a.id
            HAVING COUNT(DISTINCT d.id) > 0
            ORDER BY visits DESC, last_seen DESC"""
        ).fetchall()
        session_counts = self._animal_visit_session_counts()
        lightness_hints = self._animal_lightness_hints()
        return [
            {
                "id": row["id"],
                "name": row["name"],
                "species_id": row["species_id"],
                "species_name": row["species_name"],
                "visits": int(row["visits"]),
                "detections": int(row["visits"]),
                "visit_sessions": session_counts.get(int(row["id"]), int(row["visits"])),
                "first_seen": row["first_seen"],
                "last_seen": row["last_seen"],
                "representative_detection_id": row["representative_detection_id"],
                "thumb_url": f"/media/detection/{row['representative_detection_id']}" if row["representative_detection_id"] else None,
                "age": row["age"],
                "age_hint": lightness_hints.get(int(row["id"])) if row["species_name"] == "Australian Magpie" and not row["age"] else None,
                "recognition_flags": self._animal_recognition_flags(
                    row["species_name"],
                    int(row["visits"]),
                    lightness_hints.get(int(row["id"])),
                ),
                "sex": row["sex"],
            }
            for row in rows
        ]

    def _animal_recognition_flags(self, species_name: str, detections: int, age_hint: dict | None) -> list[str]:
        if species_name != "Australian Magpie":
            return []
        flags: list[str] = []
        if detections <= 4:
            flags.append("few samples")
        if age_hint and age_hint.get("label") == "Age unclear":
            flags.append("check species")
        if age_hint is None:
            flags.append("age unknown")
        return flags

    def _animal_lightness_hints(self, sample_limit: int = 10) -> dict[int, dict]:
        rows = self.connection.execute(
            """
            SELECT a.id,d.crop_path
            FROM animals a
            JOIN species s ON s.id=a.species_id
            JOIN detections d ON d.animal_id=a.id
            WHERE s.common_name='Australian Magpie' AND d.crop_path IS NOT NULL
            ORDER BY a.id,d.created_at DESC,d.id DESC
            """
        ).fetchall()
        paths_by_animal: dict[int, list[Path]] = {}
        for row in rows:
            animal_id = int(row["id"])
            if len(paths_by_animal.get(animal_id, [])) >= sample_limit:
                continue
            path = Path(row["crop_path"])
            if path.is_file():
                paths_by_animal.setdefault(animal_id, []).append(path)
        if not paths_by_animal:
            return {}
        try:
            import cv2
            import numpy as np
        except Exception:
            return {}

        hints: dict[int, dict] = {}
        for animal_id, paths in paths_by_animal.items():
            white_ratios: list[float] = []
            dark_ratios: list[float] = []
            contrasts: list[float] = []
            for path in paths:
                image = cv2.imread(str(path))
                if image is None or image.size == 0:
                    continue
                resized = cv2.resize(image, (128, 128), interpolation=cv2.INTER_AREA)
                # Focus on the central crop where the detector box usually places the bird.
                h, w = resized.shape[:2]
                central = resized[h // 8 : h - h // 8, w // 8 : w - w // 8]
                hsv = cv2.cvtColor(central, cv2.COLOR_BGR2HSV)
                gray = cv2.cvtColor(central, cv2.COLOR_BGR2GRAY)
                hue = hsv[:, :, 0]
                saturation = hsv[:, :, 1]
                value = hsv[:, :, 2]
                green_background = (hue >= 35) & (hue <= 90) & (saturation > 45)
                blue_overlay = (hue >= 95) & (hue <= 135) & (saturation > 35)
                bird_mask = ~(green_background | blue_overlay)
                if int(bird_mask.sum()) < 500:
                    bird_mask = value > 20
                bird_values = gray[bird_mask]
                bird_saturation = saturation[bird_mask]
                if bird_values.size < 300:
                    continue
                white_mask = (bird_values >= 145) & (bird_saturation <= 95)
                dark_mask = bird_values <= 75
                white_ratios.append(float(white_mask.mean()))
                dark_ratios.append(float(dark_mask.mean()))
                contrasts.append(float(np.percentile(bird_values, 90) - np.percentile(bird_values, 10)))
            if not white_ratios:
                continue
            white_ratio = sum(white_ratios) / len(white_ratios)
            dark_ratio = sum(dark_ratios) / len(dark_ratios)
            contrast = sum(contrasts) / len(contrasts)
            if white_ratio >= 0.18 and contrast >= 75:
                label = "Likely adult"
                reason = "strong black-white plumage"
            elif white_ratio >= 0.08 and dark_ratio >= 0.22:
                label = "Possible juvenile"
                reason = "partial pale plumage"
            else:
                label = "Age unclear"
                reason = "not enough plumage contrast"
            hints[animal_id] = {
                "label": label,
                "reason": reason,
                "white_ratio": round(white_ratio, 3),
                "dark_ratio": round(dark_ratio, 3),
                "contrast": round(contrast, 1),
                "samples": len(white_ratios),
            }
        return hints

    def _animal_visit_session_counts(self, frame_gap: int = 120, time_gap_seconds: float = 180.0) -> dict[int, int]:
        rows = self.connection.execute(
            """
            SELECT d.animal_id,f.video_id,f.frame_number,f.timestamp_seconds
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            WHERE d.animal_id IS NOT NULL
            ORDER BY d.animal_id,f.video_id,f.frame_number,d.id
            """
        ).fetchall()
        counts: dict[int, int] = {}
        previous: dict[int, tuple[int, int, float | None]] = {}
        for row in rows:
            animal_id = int(row["animal_id"])
            video_id = int(row["video_id"])
            frame_number = int(row["frame_number"])
            timestamp = row["timestamp_seconds"]
            last = previous.get(animal_id)
            if last is None or last[0] != video_id:
                counts[animal_id] = counts.get(animal_id, 0) + 1
            elif timestamp is not None and last[2] is not None:
                if float(timestamp) - float(last[2]) > time_gap_seconds:
                    counts[animal_id] = counts.get(animal_id, 0) + 1
            elif frame_number - last[1] > frame_gap:
                counts[animal_id] = counts.get(animal_id, 0) + 1
            previous[animal_id] = (video_id, frame_number, timestamp)
        return counts

    def detection_detail(self, detection_id: int) -> dict | None:
        row = self.connection.execute(
            """
            SELECT d.id,d.detected_label,d.confidence,d.crop_path,d.review_status,
                   d.species_id,s.common_name AS species_name,d.animal_id,
                   v.path AS video_path,f.frame_number
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            JOIN videos v ON v.id=f.video_id
            LEFT JOIN species s ON s.id=d.species_id
            WHERE d.id=?
            """,
            (detection_id,),
        ).fetchone()
        return dict(row) if row else None

    def animal_recent_detections(self, animal_id: int, limit: int = 4) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT d.id, d.crop_path, d.created_at, f.frame_number, v.path AS video_path
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            JOIN videos v ON v.id=f.video_id
            WHERE d.animal_id=? AND d.crop_path IS NOT NULL
            ORDER BY d.created_at DESC
            LIMIT ?
            """,
            (animal_id, limit),
        ).fetchall()
        return [
            {"id": r["id"], "crop_path": r["crop_path"], "created_at": r["created_at"], "frame_number": r["frame_number"], "video_path": r["video_path"]}
            for r in rows
        ]

    def detector_mistakes(
        self,
        species_name: str = "Australian Magpie",
        raw_labels: tuple[str, ...] = ("cat", "dog"),
        limit: int = 24,
    ) -> list[dict]:
        labels = [label.lower() for label in raw_labels if label.strip()]
        if not labels:
            return []
        placeholders = ",".join("?" for _ in labels)
        rows = self.connection.execute(
            f"""
            SELECT d.id,d.detected_label,d.confidence,d.review_status,d.species_id,
                   s.common_name AS species_name,d.animal_id,a.name AS animal_name,
                   f.frame_number,v.path AS video_path,d.created_at
            FROM detections d
            JOIN species s ON s.id=d.species_id
            JOIN frames f ON f.id=d.frame_id
            JOIN videos v ON v.id=f.video_id
            LEFT JOIN animals a ON a.id=d.animal_id
            WHERE s.common_name=?
              AND LOWER(d.detected_label) IN ({placeholders})
            ORDER BY d.created_at DESC,d.id DESC
            LIMIT ?
            """,
            (species_name, *labels, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def animal_duplicate_suggestions(
        self,
        threshold: float = 0.88,
        limit: int = 20,
    ) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT a.id,a.name,a.species_id,s.common_name AS species_name,ae.vector,
                   COUNT(d.id) AS visits,MAX(d.created_at) AS last_seen
            FROM animal_embeddings ae
            JOIN animals a ON a.id=ae.animal_id
            JOIN species s ON s.id=a.species_id
            LEFT JOIN detections d ON d.animal_id=a.id
            GROUP BY a.id
            HAVING COUNT(d.id) > 0
            ORDER BY s.common_name,a.id
            """
        ).fetchall()
        if len(rows) < 2:
            return []
        import numpy as np

        suggestions: list[dict] = []
        ignored_pairs = self.animal_comparison_decision_pairs("different")
        for index, left in enumerate(rows):
            left_vector = np.frombuffer(left["vector"], dtype=np.float32)
            for right in rows[index + 1 :]:
                if int(left["species_id"]) != int(right["species_id"]):
                    continue
                pair = tuple(sorted((int(left["id"]), int(right["id"]))))
                if pair in ignored_pairs:
                    continue
                right_vector = np.frombuffer(right["vector"], dtype=np.float32)
                if left_vector.size != right_vector.size:
                    continue
                score = float(np.dot(left_vector, right_vector))
                if score < threshold:
                    continue
                suggestions.append(
                    {
                        "score": score,
                        "species_name": left["species_name"],
                        "left": {
                            "id": int(left["id"]),
                            "name": left["name"],
                            "visits": int(left["visits"]),
                            "last_seen": left["last_seen"],
                        },
                        "right": {
                            "id": int(right["id"]),
                            "name": right["name"],
                            "visits": int(right["visits"]),
                            "last_seen": right["last_seen"],
                        },
                    }
                )
        suggestions.sort(key=lambda item: item["score"], reverse=True)
        return suggestions[:limit]

    def merge_animals(
        self,
        keep_animal_id: int,
        merge_animal_id: int,
        *,
        match_score: float | None = None,
        method: str = "manual",
    ) -> int:
        if keep_animal_id == merge_animal_id:
            raise ValueError("Choose two different tracked animals to merge")
        keep = self.connection.execute(
            "SELECT id,name,species_id FROM animals WHERE id=?",
            (keep_animal_id,),
        ).fetchone()
        merge = self.connection.execute(
            "SELECT id,name,species_id FROM animals WHERE id=?",
            (merge_animal_id,),
        ).fetchone()
        if not keep or not merge:
            raise ValueError("Tracked animal was not found")
        if int(keep["species_id"]) != int(merge["species_id"]):
            raise ValueError("Only tracked animals from the same species can be merged")

        with self.connection:
            updated = self.connection.execute(
                "UPDATE detections SET animal_id=? WHERE animal_id=?",
                (keep_animal_id, merge_animal_id),
            ).rowcount
            self.connection.execute(
                "UPDATE animal_traits SET animal_id=? WHERE animal_id=?",
                (keep_animal_id, merge_animal_id),
            )
            self.connection.execute(
                """
                INSERT INTO animal_merge_history
                (kept_animal_id,merged_animal_id,kept_name,merged_name,species_id,match_score,method,moved_detections)
                VALUES (?,?,?,?,?,?,?,?)
                """,
                (
                    keep_animal_id,
                    merge_animal_id,
                    keep["name"],
                    merge["name"],
                    keep["species_id"],
                    match_score,
                    method,
                    int(updated),
                ),
            )
            self.connection.execute("DELETE FROM animal_embeddings WHERE animal_id=?", (merge_animal_id,))
            self.connection.execute("DELETE FROM animals WHERE id=?", (merge_animal_id,))
            self.connection.execute("DELETE FROM animal_embeddings WHERE animal_id=?", (keep_animal_id,))
        return int(updated)

    def auto_merge_duplicate_animals(
        self,
        threshold: float = 0.995,
        limit: int = 10,
    ) -> list[dict]:
        merged: list[dict] = []
        remaining = max(0, int(limit))
        while remaining:
            suggestions = self.animal_duplicate_suggestions(threshold=threshold, limit=1)
            if not suggestions:
                break
            suggestion = suggestions[0]
            left = suggestion["left"]
            right = suggestion["right"]
            keep = left if int(left["visits"]) >= int(right["visits"]) else right
            merge = right if keep is left else left
            try:
                moved = self.merge_animals(
                    int(keep["id"]),
                    int(merge["id"]),
                    match_score=float(suggestion["score"]),
                    method="auto",
                )
            except ValueError:
                break
            merged.append(
                {
                    "score": suggestion["score"],
                    "species_name": suggestion["species_name"],
                    "kept": keep,
                    "merged": merge,
                    "moved_detections": moved,
                }
            )
            remaining -= 1
        return merged

    def animal_merge_history(self, limit: int = 10) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT amh.id,amh.kept_animal_id,amh.merged_animal_id,amh.kept_name,amh.merged_name,
                   amh.match_score,amh.method,amh.moved_detections,amh.created_at,
                   s.common_name AS species_name
            FROM animal_merge_history amh
            LEFT JOIN species s ON s.id=amh.species_id
            ORDER BY amh.created_at DESC, amh.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "kept_animal_id": row["kept_animal_id"],
                "merged_animal_id": row["merged_animal_id"],
                "kept_name": row["kept_name"],
                "merged_name": row["merged_name"],
                "species_name": row["species_name"],
                "match_score": row["match_score"],
                "method": row["method"],
                "moved_detections": int(row["moved_detections"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def mark_animals_different(
        self,
        left_animal_id: int,
        right_animal_id: int,
        *,
        reviewer: str = "local user",
    ) -> None:
        if left_animal_id == right_animal_id:
            raise ValueError("Choose two different tracked animals to compare")
        left = self.connection.execute(
            "SELECT id FROM animals WHERE id=?",
            (left_animal_id,),
        ).fetchone()
        right = self.connection.execute(
            "SELECT id FROM animals WHERE id=?",
            (right_animal_id,),
        ).fetchone()
        if not left or not right:
            raise ValueError("Tracked animal was not found")
        first_id, second_id = sorted((int(left_animal_id), int(right_animal_id)))
        with self.connection:
            self.connection.execute(
                """
                INSERT OR IGNORE INTO animal_comparison_decisions
                (left_animal_id,right_animal_id,decision,reviewer)
                VALUES (?,?,?,?)
                """,
                (first_id, second_id, "different", reviewer),
            )

    def animal_comparison_decision_pairs(self, decision: str = "different") -> set[tuple[int, int]]:
        rows = self.connection.execute(
            """
            SELECT left_animal_id,right_animal_id
            FROM animal_comparison_decisions
            WHERE decision=?
            """,
            (decision,),
        ).fetchall()
        return {
            (int(row["left_animal_id"]), int(row["right_animal_id"]))
            for row in rows
        }

    def delete_empty_animals(self) -> int:
        with self.connection:
            rows = self.connection.execute(
                """
                SELECT a.id
                FROM animals a
                LEFT JOIN detections d ON d.animal_id=a.id
                WHERE d.id IS NULL
                """
            ).fetchall()
            animal_ids = [int(row["id"]) for row in rows]
            if not animal_ids:
                return 0
            placeholders = ",".join("?" for _ in animal_ids)
            self.connection.execute(f"DELETE FROM animal_embeddings WHERE animal_id IN ({placeholders})", animal_ids)
            self.connection.execute(f"DELETE FROM animal_traits WHERE animal_id IN ({placeholders})", animal_ids)
            self.connection.execute(f"DELETE FROM animals WHERE id IN ({placeholders})", animal_ids)
        return len(animal_ids)

    def dashboard_summary(self) -> dict:
        tables = ("videos", "detections", "species", "reference_images", "animals")
        result = {name: int(self.connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]) for name in tables}
        result["unreviewed"] = int(self.connection.execute("SELECT COUNT(*) FROM detections WHERE review_status='unreviewed'").fetchone()[0])
        status_rows = self.connection.execute(
            "SELECT status, COUNT(*) AS count FROM videos GROUP BY status"
        ).fetchall()
        result["video_status"] = {
            str(row["status"] or "unknown"): int(row["count"]) for row in status_rows
        }
        current = self.connection.execute(
            """
            SELECT path,last_frame_scanned,frame_count,processed_at
            FROM videos
            WHERE status='processing'
            ORDER BY processed_at DESC, id DESC
            LIMIT 1
            """
        ).fetchone()
        result["current_video"] = (
            {
                "path": current["path"],
                "name": Path(str(current["path"])).name,
                "last_frame_scanned": int(current["last_frame_scanned"] or 0),
                "frame_count": int(current["frame_count"] or 0),
                "processed_at": current["processed_at"],
            }
            if current
            else None
        )
        return result

    def species_counts(self, limit: int = 10) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT s.id, s.common_name AS species_name, COUNT(d.id) AS detections
            FROM detections d
            JOIN species s ON s.id=d.species_id
            GROUP BY s.id
            ORDER BY detections DESC, s.common_name ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "species_name": row["species_name"],
                "detections": int(row["detections"]),
            }
            for row in rows
        ]

    def unclassified_bird_detections(self, limit: int = 80) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT d.id,d.confidence,d.crop_path,d.created_at,f.frame_number,v.path AS video_path
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            JOIN videos v ON v.id=f.video_id
            WHERE d.detected_label='bird'
              AND (d.species_id IS NULL OR d.animal_id IS NULL)
              AND d.crop_path IS NOT NULL
            ORDER BY d.created_at DESC,d.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "confidence": float(row["confidence"]),
                "crop_url": f"/media/detection/{int(row['id'])}",
                "frame_number": int(row["frame_number"]),
                "created_at": row["created_at"],
                "video_path": row["video_path"],
            }
            for row in rows
        ]

    def reset_species_to_unknown(
        self,
        source_species_id: int,
        unknown_species_name: str = "Unknown Bird",
    ) -> dict[str, int | str]:
        unknown_species_id = self.species_id_by_name(unknown_species_name, "bird")
        source = self.connection.execute(
            "SELECT common_name FROM species WHERE id=?",
            (source_species_id,),
        ).fetchone()
        if not source:
            raise ValueError("Source species was not found")
        if int(source_species_id) == int(unknown_species_id):
            return {
                "source_species": str(source["common_name"]),
                "target_species": unknown_species_name,
                "detections": 0,
                "animals": 0,
            }
        with self.connection:
            detections = self.connection.execute(
                """
                UPDATE detections
                SET species_id=?, animal_id=NULL, review_status='unreviewed'
                WHERE species_id=?
                """,
                (unknown_species_id, source_species_id),
            ).rowcount
            animals = self.connection.execute(
                "UPDATE animals SET species_id=?, name=? || ' #' || id WHERE species_id=?",
                (unknown_species_id, unknown_species_name, source_species_id),
            ).rowcount
        return {
            "source_species": str(source["common_name"]),
            "target_species": unknown_species_name,
            "detections": int(detections),
            "animals": int(animals),
        }

    def review_queue(self, limit: int = 100, per_group: int = 3, exclude_labels: list[str] | None = None, exclude_threshold: float | None = None) -> list[dict]:
        """Return review queue, optionally excluding detections where the detected_label contains
        any substring in `exclude_labels` (case-insensitive) and confidence >= `exclude_threshold`.
        """
        exclude_labels = [s.lower() for s in (exclude_labels or [])]
        if exclude_labels and exclude_threshold is not None:
            sql = f"""SELECT id,detected_label,confidence,crop_path,review_status,species_id,species_name,animal_id,video_path,frame_number FROM (
            SELECT d.id,d.detected_label,d.confidence,d.crop_path,d.review_status,d.species_id,s.common_name AS species_name,d.animal_id,v.path AS video_path,f.frame_number,
                ROW_NUMBER() OVER (PARTITION BY COALESCE(d.animal_id, d.detected_label) ORDER BY d.id DESC) AS rn
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            JOIN videos v ON v.id=f.video_id
            LEFT JOIN species s ON s.id=d.species_id
            WHERE d.review_status='unreviewed'
              AND NOT (
                  ({' OR '.join(['LOWER(d.detected_label) LIKE ?' for _ in exclude_labels])})
                  AND d.confidence >= ?
              )
        )
        WHERE rn <= ?
        ORDER BY id DESC
        LIMIT ?"""
            db_params = tuple(f"%{s}%" for s in exclude_labels) + (exclude_threshold, per_group, limit)
            rows = self.connection.execute(sql, db_params).fetchall()
        else:
            rows = self.connection.execute("""SELECT id,detected_label,confidence,crop_path,review_status,species_id,species_name,animal_id,video_path,frame_number FROM (
            SELECT d.id,d.detected_label,d.confidence,d.crop_path,d.review_status,d.species_id,s.common_name AS species_name,d.animal_id,v.path AS video_path,f.frame_number,
                ROW_NUMBER() OVER (PARTITION BY COALESCE(d.animal_id, d.detected_label) ORDER BY d.id DESC) AS rn
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            JOIN videos v ON v.id=f.video_id
            LEFT JOIN species s ON s.id=d.species_id
            WHERE d.review_status='unreviewed'
        )
        WHERE rn <= ?
        ORDER BY id DESC
        LIMIT ?""", (per_group, limit)).fetchall()
        return [dict(row) for row in rows]

    def species_with_references(self) -> list[dict]:
        rows = self.connection.execute("""SELECT s.id,s.common_name,r.image_path FROM species s
            LEFT JOIN reference_images r ON r.species_id=s.id AND r.approved=1 ORDER BY s.common_name,r.id""").fetchall()
        grouped: dict[int, dict] = {}
        for row in rows:
            item = grouped.setdefault(row["id"], {"id": row["id"], "name": row["common_name"], "references": []})
            if row["image_path"]: item["references"].append(row["image_path"])
        return list(grouped.values())

    def ensure_auto_group(self, species_id: int, species_name: str) -> int:
        auto_name = f"{species_name} Auto Group"
        row = self.connection.execute(
            "SELECT id FROM animals WHERE species_id=? AND name=?",
            (species_id, auto_name),
        ).fetchone()
        if row:
            return int(row[0])
        return self.create_animal(species_id, auto_name)

    def auto_group_untracked_detections(self, birds_only: bool = True) -> list[tuple[str, int, int]]:
        select_where = "WHERE d.species_id IS NOT NULL AND d.animal_id IS NULL"
        update_where = "WHERE species_id IS NOT NULL AND animal_id IS NULL"
        if birds_only:
            select_where += " AND d.detected_label='bird'"
            update_where += " AND detected_label='bird'"
        rows = self.connection.execute(
            f"""
            SELECT d.species_id, s.common_name AS species_name, COUNT(*) AS cnt
            FROM detections d
            JOIN species s ON s.id=d.species_id
            {select_where}
            GROUP BY d.species_id, s.common_name
            ORDER BY cnt DESC, s.common_name ASC
            """
        ).fetchall()

        results: list[tuple[str, int, int]] = []
        with self.connection:
            for row in rows:
                species_id = int(row["species_id"])
                species_name = row["species_name"]
                animal_id = self.ensure_auto_group(species_id, species_name)
                updated = self.connection.execute(
                    f"UPDATE detections SET animal_id=? {update_where} AND species_id=?",
                    (animal_id, species_id),
                ).rowcount
                results.append((species_name, animal_id, int(updated)))
        return results

    def auto_identify_species_visits(
        self,
        species_name: str = "Australian Magpie",
        id_prefix: str | None = "AMAG",
        frame_window: int = 120,
    ) -> list[tuple[str, int, int]]:
        """Create stable individual IDs for untracked same-species detections.

        Consecutive detections in the same video inside ``frame_window`` are treated as
        one visit from one bird. A new unique ID is created for each new visit.
        """
        species_row = self.connection.execute(
            "SELECT id, common_name FROM species WHERE common_name=?",
            (species_name,),
        ).fetchone()
        if not species_row:
            return []

        species_id = int(species_row["id"])
        if id_prefix is None:
            id_prefix = self._species_id_prefix(species_name)
        rows = self.connection.execute(
            """
            SELECT d.id, f.video_id, f.frame_number
            FROM detections d
            JOIN frames f ON f.id=d.frame_id
            WHERE d.species_id=? AND d.animal_id IS NULL
            ORDER BY f.video_id, f.frame_number, d.id
            """,
            (species_id,),
        ).fetchall()
        if not rows:
            return []

        columns = [row["name"] for row in self.connection.execute("PRAGMA table_info(animals)").fetchall()]
        results: list[tuple[str, int, int]] = []
        current_video_id: int | None = None
        current_animal_id: int | None = None
        last_frame: int | None = None
        current_count = 0

        with self.connection:
            for row in rows:
                video_id = int(row["video_id"])
                frame_number = int(row["frame_number"])
                starts_new_visit = (
                    current_animal_id is None
                    or current_video_id != video_id
                    or last_frame is None
                    or frame_number - last_frame > frame_window
                )
                if starts_new_visit:
                    if current_animal_id is not None:
                        results.append((species_name, current_animal_id, current_count))
                    code = self._next_available_animal_code(species_id, id_prefix, columns)
                    current_animal_id = self.create_animal(species_id, code)
                    current_video_id = video_id
                    current_count = 0
                self.connection.execute(
                    "UPDATE detections SET animal_id=?, review_status='accepted' WHERE id=?",
                    (current_animal_id, int(row["id"])),
                )
                current_count += 1
                last_frame = frame_number

            if current_animal_id is not None:
                results.append((species_name, current_animal_id, current_count))

        return results

    def auto_identify_learned_species_visits(
        self,
        frame_window: int = 120,
        min_detections: int = 2,
    ) -> list[tuple[str, int, int]]:
        rows = self.connection.execute(
            """
            SELECT s.common_name AS species_name, COUNT(*) AS cnt
            FROM detections d
            JOIN species s ON s.id=d.species_id
            WHERE d.detected_label='bird'
              AND d.animal_id IS NULL
              AND d.species_id IS NOT NULL
              AND s.common_name NOT IN ('Unknown Bird', 'Unknown Animal')
            GROUP BY s.common_name
            HAVING COUNT(*) >= ?
            ORDER BY s.common_name
            """,
            (min_detections,),
        ).fetchall()
        results: list[tuple[str, int, int]] = []
        for row in rows:
            results.extend(
                self.auto_identify_species_visits(
                    row["species_name"],
                    id_prefix=None,
                    frame_window=frame_window,
                )
            )
        return results

    def repair_tracked_animals_from_detections(
        self,
        magpie_species_name: str = "Australian Magpie",
        magpie_id_prefix: str = "AMAG",
    ) -> tuple[int, int]:
        """Repair legacy tracked animals using the species already assigned to detections.

        Returns ``(species_updates, renamed_magpies)``.
        """
        columns = [row["name"] for row in self.connection.execute("PRAGMA table_info(animals)").fetchall()]
        unknown_species = self.connection.execute(
            "SELECT id FROM species WHERE common_name='Unknown Animal'"
        ).fetchone()
        unknown_species_id = int(unknown_species[0]) if unknown_species else None
        magpie_species = self.connection.execute(
            "SELECT id FROM species WHERE common_name=?",
            (magpie_species_name,),
        ).fetchone()
        magpie_species_id = int(magpie_species[0]) if magpie_species else None

        animals = self.connection.execute("SELECT id,species_id,name FROM animals").fetchall()
        species_updates = 0
        renamed_magpies = 0
        with self.connection:
            for animal in animals:
                counts = self.connection.execute(
                    """
                    SELECT species_id, COUNT(*) AS cnt
                    FROM detections
                    WHERE animal_id=? AND species_id IS NOT NULL
                    GROUP BY species_id
                    ORDER BY cnt DESC
                    """,
                    (int(animal["id"]),),
                ).fetchall()
                if not counts:
                    continue
                dominant_species_id = int(counts[0]["species_id"])
                dominant_count = int(counts[0]["cnt"])
                total_count = sum(int(row["cnt"]) for row in counts)
                if dominant_count >= max(1, total_count / 2) and (
                    int(animal["species_id"]) != dominant_species_id
                    and (unknown_species_id is None or int(animal["species_id"]) == unknown_species_id)
                ):
                    self.connection.execute(
                        "UPDATE animals SET species_id=? WHERE id=?",
                        (dominant_species_id, int(animal["id"])),
                    )
                    species_updates += 1

                name = str(animal["name"] or "")
                if (
                    magpie_species_id is not None
                    and dominant_species_id == magpie_species_id
                    and (name.startswith("auto") or not name.strip())
                ):
                    code = self._next_available_animal_code(
                        magpie_species_id,
                        magpie_id_prefix,
                        columns,
                    )
                    assignments = ["name=?"]
                    values: list[object] = [code]
                    if "individual_code" in columns:
                        assignments.append("individual_code=?")
                        values.append(code)
                    values.append(int(animal["id"]))
                    self.connection.execute(
                        f"UPDATE animals SET {','.join(assignments)} WHERE id=?",
                        tuple(values),
                    )
                    renamed_magpies += 1

        return species_updates, renamed_magpies

    def review_detection(
        self,
        detection_id: int,
        species_id: int | None,
        accepted: bool,
        reviewer: str,
        note: str = "",
        animal_id: int | None = None,
        individual_code: str | None = None,
        age: str | None = None,
        sex: str | None = None,
    ) -> None:
        with self.connection:
            if accepted and species_id is None:
                raise ValueError("A confirmed detection needs a species")
            status = "accepted" if accepted else "rejected"
            if accepted:
                if animal_id is None:
                    if individual_code is None:
                        animal_id = self._suggest_existing_animal_for_detection(detection_id, species_id)
                    if animal_id is None:
                        animal_id = self.create_animal(species_id, individual_code)
                else:
                    existing = self.connection.execute("SELECT id,species_id FROM animals WHERE id=?", (animal_id,)).fetchone()
                    if not existing:
                        raise ValueError("Selected animal does not exist")
                    if existing["species_id"] != species_id:
                        raise ValueError("Selected animal does not match the chosen species")
                self.connection.execute(
                    "UPDATE detections SET species_id=?,animal_id=?,review_status=? WHERE id=?",
                    (species_id, animal_id, status, detection_id),
                )
                if age is not None and str(age).strip():
                    self._insert_animal_trait(animal_id, "age", str(age).strip())
                if sex is not None and str(sex).strip():
                    self._insert_animal_trait(animal_id, "sex", str(sex).strip())
            else:
                self.connection.execute(
                    "UPDATE detections SET species_id=NULL,animal_id=NULL,review_status=? WHERE id=?",
                    (status, detection_id),
                )
            label = "confirmed" if accepted else "not_an_animal"
            self.connection.execute("INSERT INTO detection_labels(detection_id,species_id,label,is_correct,reviewer) VALUES (?,?,?,?,?)", (detection_id, species_id, label, int(accepted), reviewer))
            self.connection.execute("INSERT INTO reviews(detection_id,reviewer,action,note) VALUES (?,?,?,?)", (detection_id, reviewer, label, note))

    def detection_crop(self, detection_id: int) -> Path:
        row = self.connection.execute("SELECT crop_path FROM detections WHERE id=?", (detection_id,)).fetchone()
        if not row or not row[0]: raise FileNotFoundError("Detection crop was not found")
        return Path(row[0])

    def accept_identity_match(self, detection_id: int, suggestion: dict, reviewer: str = "identity auto-match") -> None:
        animal_id = int(suggestion["animal_id"])
        species_id = int(suggestion["species_id"])
        score = float(suggestion["score"])
        note = f"Auto-accepted from identity match {suggestion.get('name') or animal_id} ({score * 100:.1f}%)"
        self.review_detection(
            detection_id=detection_id,
            species_id=species_id,
            accepted=True,
            reviewer=reviewer,
            note=note,
            animal_id=animal_id,
        )

    def auto_accept_identity_matches(
        self,
        threshold: float = 0.9,
        min_margin: float = 0.03,
        limit: int | None = None,
    ) -> list[dict]:
        rows = self.connection.execute(
            """
            SELECT d.id
            FROM detections d
            JOIN detection_embeddings de ON de.detection_id=d.id
            WHERE d.review_status='unreviewed'
            ORDER BY d.id DESC
            """
        ).fetchall()
        accepted: list[dict] = []
        for row in rows:
            if limit is not None and len(accepted) >= limit:
                break
            detection_id = int(row["id"])
            suggestion = self.find_best_animal_for_detection(detection_id, threshold=threshold)
            if not suggestion or float(suggestion.get("margin", 0)) < min_margin:
                continue
            self.accept_identity_match(detection_id, suggestion)
            accepted.append(
                {
                    "detection_id": detection_id,
                    "animal_id": suggestion["animal_id"],
                    "animal_name": suggestion["name"],
                    "species_id": suggestion["species_id"],
                    "species_name": suggestion["species_name"],
                    "score": suggestion["score"],
                    "margin": suggestion["margin"],
                }
            )
        return accepted

    def fix_detector_mistakes_from_identity(
        self,
        species_name: str = "Australian Magpie",
        raw_labels: tuple[str, ...] = ("cat", "dog"),
        threshold: float = 0.85,
        min_margin: float = 0.03,
        limit: int | None = None,
    ) -> list[dict]:
        """Accept wrong detector labels when identity matching clearly identifies a species."""
        labels = [label.lower() for label in raw_labels if label.strip()]
        if not labels:
            return []
        species_row = self.connection.execute(
            "SELECT id FROM species WHERE common_name=?",
            (species_name,),
        ).fetchone()
        if not species_row:
            return []
        species_id = int(species_row["id"])
        placeholders = ",".join("?" for _ in labels)
        rows = self.connection.execute(
            f"""
            SELECT d.id
            FROM detections d
            JOIN detection_embeddings de ON de.detection_id=d.id
            WHERE d.review_status='unreviewed'
              AND LOWER(d.detected_label) IN ({placeholders})
            ORDER BY d.id DESC
            """,
            tuple(labels),
        ).fetchall()
        fixed: list[dict] = []
        for row in rows:
            if limit is not None and len(fixed) >= limit:
                break
            detection_id = int(row["id"])
            suggestion = self.find_best_animal_for_detection(detection_id, threshold=threshold)
            if (
                not suggestion
                or int(suggestion["species_id"]) != species_id
                or float(suggestion.get("margin", 0)) < min_margin
            ):
                continue
            self.accept_identity_match(
                detection_id,
                suggestion,
                reviewer="detector mistake fixer",
            )
            fixed.append(
                {
                    "detection_id": detection_id,
                    "animal_id": suggestion["animal_id"],
                    "animal_name": suggestion["name"],
                    "species_id": suggestion["species_id"],
                    "species_name": suggestion["species_name"],
                    "score": suggestion["score"],
                    "margin": suggestion["margin"],
                }
            )
        return fixed

    def find_best_animal_for_detection(self, detection_id: int, threshold: float = 0.82) -> dict | None:
        """Return best matching animal for a detection using stored embeddings.
        Returns dict with keys: animal_id, name, species_id, species_name, score
        or None if no match above threshold.
        """
        row = self.connection.execute(
            "SELECT de.vector,d.species_id FROM detection_embeddings de JOIN detections d ON d.id=de.detection_id WHERE de.detection_id=?",
            (detection_id,),
        ).fetchone()
        if not row:
            return None
        det_vec = row["vector"]
        species_id = row["species_id"]
        params: tuple[object, ...] = ()
        species_filter = ""
        if species_id is not None:
            species_filter = " WHERE a.species_id=?"
            params = (int(species_id),)
        rows = self.connection.execute(
            f"SELECT a.id, a.name, a.species_id, s.common_name AS species_name, ae.vector FROM animal_embeddings ae JOIN animals a ON a.id=ae.animal_id JOIN species s ON s.id=a.species_id{species_filter}",
            params,
        ).fetchall()
        if not rows:
            return None
        import numpy as np
        det_arr = np.frombuffer(det_vec, dtype=np.float32)
        scored = []
        for r in rows:
            vec = np.frombuffer(r['vector'], dtype=np.float32)
            # cosine similarity (vectors are normalized)
            if det_arr.size != vec.size:
                continue
            score = float(np.dot(det_arr, vec))
            scored.append((score, r))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored:
            return None
        best_score, best = scored[0]
        runner_up_score = scored[1][0] if len(scored) > 1 else 0.0
        margin = best_score - runner_up_score
        if best is None or best_score < threshold:
            return None
        return {
            "animal_id": int(best['id']),
            "name": best['name'],
            "species_id": int(best['species_id']),
            "species_name": best['species_name'],
            "score": float(best_score),
            "runner_up_score": float(runner_up_score),
            "margin": float(margin),
        }


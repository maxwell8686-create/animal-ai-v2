"""Local-only Flask dashboard. Human confirmation, not a species model, is authoritative."""

from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import csv
import io
from collections import deque
from dataclasses import replace
from pathlib import Path

from flask import Flask, abort, jsonify, redirect, render_template, request, send_file
from werkzeug.exceptions import BadRequest
from flask import Response, stream_with_context

from animal_ai.config import AppConfig, ScanFilter
from animal_ai.detection import VideoDetector
from animal_ai.embeddings import backfill_embeddings, rebuild_animal_embeddings
from animal_ai.species_learning import (
    DEFAULT_SPECIES_DATASET,
    classify_bird_detections,
    export_confirmed_examples,
    learning_readiness,
    prepare_species_dataset,
)
from animal_ai.storage.repository import RegistryRepository

logger = logging.getLogger("animal_ai.web")


def _optional_text(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_int(value: object) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _species_folder_name(species_name: str) -> str:
    return species_name.replace("/", "_").replace("\\", "_").strip()


def _animal_name_sort_key(animal: dict) -> tuple[str, int, str]:
    name = str(animal.get("name") or f"Animal {animal.get('id')}")
    match = re.search(r"^(.*?)(\d+)$", name)
    if not match:
        return (name.lower(), 0, name.lower())
    return (match.group(1).lower(), int(match.group(2)), name.lower())


def _copy_detection_to_known_species(source: Path, known_species_root: Path, species_name: str, detection_id: int) -> Path:
    destination_dir = known_species_root / _species_folder_name(species_name)
    destination_dir.mkdir(parents=True, exist_ok=True)
    destination_path = destination_dir / f"reviewed_{detection_id}_{source.name}"
    if not destination_path.exists():
        shutil.copy2(source, destination_path)
    return destination_path


def _annotate_suggested_species(item: dict, suggestion: dict, min_score: float = 0.9) -> None:
    item["suggested_animal"] = suggestion
    if suggestion.get("score", 0) >= min_score:
        item["suggested_species_id"] = suggestion["species_id"]
        item["suggested_species_name"] = suggestion["species_name"]


def _identity_acceptance_summary(accepted: list[dict], limit: int = 6) -> str:
    counts: dict[str, int] = {}
    for item in accepted:
        name = str(item.get("animal_name") or item.get("animal_id") or "unknown")
        counts[name] = counts.get(name, 0) + 1
    parts = [f"{name} x{count}" for name, count in sorted(counts.items())[:limit]]
    remaining = max(0, len(counts) - limit)
    if remaining:
        parts.append(f"{remaining} more ID(s)")
    return ", ".join(parts)


AUTO_ACCEPT_IDENTITY_THRESHOLD = 0.9
AUTO_ACCEPT_IDENTITY_MIN_MARGIN = 0.03
FAST_SCAN_IMAGE_SIZE = 480
FAST_SCAN_FRAME_STRIDE = 15
FAST_SCAN_BATCH_SIZE = 6
COCO_ANIMAL_LABELS = (
    "bird",
    "cat",
    "dog",
    "horse",
    "sheep",
    "cow",
    "elephant",
    "bear",
    "zebra",
    "giraffe",
    "possum",
)


def _fast_scan_config(config: AppConfig) -> AppConfig:
    return replace(
        config,
        detection=replace(
            config.detection,
            image_size=min(config.detection.image_size, FAST_SCAN_IMAGE_SIZE),
            frame_stride=max(config.detection.frame_stride, FAST_SCAN_FRAME_STRIDE),
            batch_size=max(config.detection.batch_size, FAST_SCAN_BATCH_SIZE),
        ),
    )


def _full_rescan_config(config: AppConfig) -> AppConfig:
    labels = tuple(dict.fromkeys((*config.detection.labels, *COCO_ANIMAL_LABELS)))
    return replace(
        config,
        scan_filter=ScanFilter(modified_date="any", start_hour=None, end_hour=None),
        detection=replace(config.detection, labels=labels),
    )


class ScanService:
    def __init__(self, config: AppConfig):
        self.config = config
        self.events: deque[str] = deque(maxlen=250)
        self.lock = threading.Lock()
        # condition variable to notify SSE subscribers of new events
        self._event_cv = threading.Condition()
        self.running = False
        self.lock_path = config.paths.database.with_name("scan.lock")

    def _lock_owner_pid(self) -> int | None:
        try:
            return int(self.lock_path.read_text(encoding="utf-8").strip())
        except (FileNotFoundError, ValueError, OSError):
            return None

    def _process_is_alive(self, pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name != "nt":
            try:
                os.kill(pid, 0)
            except OSError:
                return False
            return True

        import ctypes

        process_query_limited_information = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(
            process_query_limited_information,
            False,
            pid,
        )
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)

    def _remove_stale_scan_lock(self) -> bool:
        pid = self._lock_owner_pid()
        if pid is not None and self._process_is_alive(pid):
            return False
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass
        return True

    def is_running(self) -> bool:
        if self.running:
            return True
        if not self.lock_path.exists():
            return False
        return not self._remove_stale_scan_lock()

    def _try_acquire_scan_lock(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            handle = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if not self._remove_stale_scan_lock():
                return False
            handle = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(str(os.getpid()))
        return True

    def _release_scan_lock(self) -> None:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass

    def log(self, message: str) -> None:
        with self._event_cv:
            self.events.append(message)
            # wake any subscribers waiting for new events
            try:
                self._event_cv.notify_all()
            except Exception:
                pass
        logger.info(message)

    def start(self, full_rescan: bool = False, fast_scan: bool = False) -> bool:
        with self.lock:
            if self.running or not self._try_acquire_scan_lock(): return False
            self.running = True
        mode = "full rescan" if full_rescan else "fast scan" if fast_scan else "scan"
        self.log(f"Scan queued ({mode})")
        threading.Thread(target=self._run, args=(full_rescan, fast_scan), name="animal-ai-scan", daemon=True).start()
        return True

    def _run(self, full_rescan: bool = False, fast_scan: bool = False) -> None:
        repository = None
        try:
            repository = RegistryRepository(self.config.paths.database)
            repository.sync_reference_folder(self.config.paths.known_species_root)
            scan_config = _full_rescan_config(self.config) if full_rescan else self.config
            if fast_scan:
                scan_config = _fast_scan_config(scan_config)
            mode_notes = []
            if full_rescan:
                mode_notes.append(
                    "full rescan: all dates, all hours, all COCO animal labels"
                )
            if fast_scan:
                mode_notes.append(
                    f"fast scan: stride {scan_config.detection.frame_stride}, "
                    f"image {scan_config.detection.image_size}, "
                    f"batch {scan_config.detection.batch_size}"
                )
            detector = VideoDetector(
                scan_config,
                repository,
                self.log,
                force_rescan=full_rescan,
                preserve_confirmed=full_rescan,
            )
            mode_notes.append(f"device: {detector.device_description()}")
            self.log("Detection job started" + (f" ({'; '.join(mode_notes)})" if mode_notes else ""))
            videos, detections = detector.process_all()
            magpie_species = repository.assign_species_from_source_paths()
            if magpie_species:
                self.log(f"Source-path identified Australian Magpies: {magpie_species} detection(s)")
            identified = repository.auto_identify_species_visits()
            identified_total = sum(item[2] for item in identified)
            if identified_total:
                self.log(f"Assigned unique Australian Magpie IDs: {len(identified)} bird(s), {identified_total} visit detection(s)")
            species_updates, renamed_magpies = repository.repair_tracked_animals_from_detections()
            if species_updates or renamed_magpies:
                self.log(
                    f"Repaired tracked animals: {species_updates} species update(s), "
                    f"{renamed_magpies} Magpie ID(s)"
                )
            species_model = self.config.root / "models" / "species_yolov8n-cls.pt"
            if species_model.exists():
                processed, assigned, unknown = classify_bird_detections(
                    self.config,
                    species_model,
                    self.config.root / DEFAULT_SPECIES_DATASET,
                    min_confidence=0.65,
                    min_margin=0.15,
                    overwrite=False,
                    device=self.config.detection.device,
                )
                if processed:
                    self.log(
                        f"Species-classified birds: {assigned} assigned, "
                        f"{unknown} unknown from {processed} processed"
                    )
                learned_groups = repository.auto_identify_learned_species_visits()
                learned_total = sum(item[2] for item in learned_groups)
                if learned_total:
                    self.log(
                        f"Tracked learned species visits: {len(learned_groups)} animal(s), "
                        f"{learned_total} detection(s)"
                    )
            written, updated = backfill_embeddings(self.config)
            if written or updated:
                self.log(
                    f"Updated identity fingerprints: {written} detection embedding(s), "
                    f"{updated} animal fingerprint(s)"
                )
            accepted = repository.auto_accept_identity_matches(
                threshold=AUTO_ACCEPT_IDENTITY_THRESHOLD,
                min_margin=AUTO_ACCEPT_IDENTITY_MIN_MARGIN,
            )
            if accepted:
                self.log(
                    f"Auto-accepted {len(accepted)} strong identity match(es) "
                    f"at {AUTO_ACCEPT_IDENTITY_THRESHOLD * 100:.0f}%+ "
                    f"with {AUTO_ACCEPT_IDENTITY_MIN_MARGIN * 100:.0f}%+ margin"
                )
                summary = _identity_acceptance_summary(accepted)
                if summary:
                    self.log(f"Auto-accepted IDs: {summary}")
                updated_after_accept = rebuild_animal_embeddings(repository.connection)
                if updated_after_accept:
                    self.log(
                        f"Refreshed {updated_after_accept} animal fingerprint(s) "
                        "after auto-accept"
                    )
            self.log(f"Detection job complete: {videos} video(s), {detections} detection(s)")
        except Exception as exc:
            self.log(f"ERROR: {exc}")
            logger.exception("Detection scan failed")
        finally:
            if repository is not None:
                repository.close()
            self._release_scan_lock()
            with self.lock: self.running = False


def create_app(config: AppConfig) -> Flask:
    app = Flask(__name__)
    app.logger.setLevel(logging.INFO)
    service = ScanService(config)
    app.config["SCAN_SERVICE"] = service
    # Prevent aggressive proxies or browser caches from serving stale HTML/static
    # when we're actively developing. Only relax for API endpoints that are
    # safe to cache elsewhere.
    @app.after_request
    def _no_cache_for_ui(response):
        try:
            path = request.path or ''
            if path == '/' or path.startswith('/static/') or path in ('/magpies', '/animals'):
                response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
                response.headers['Pragma'] = 'no-cache'
                response.headers['Expires'] = '0'
        except Exception:
            pass
        return response
    # Sync known species once when the web application starts.
    startup_repo = RegistryRepository(config.paths.database)
    try:
        startup_repo.sync_reference_folder(config.paths.known_species_root)
    finally:
        startup_repo.close()

    def repository() -> RegistryRepository:
        return RegistryRepository(config.paths.database)
    @app.get("/")
    def dashboard(): return render_template("index.html")

    @app.get("/magpies")
    def magpies_page():
        return redirect("/#magpie-review")

    @app.get("/animals")
    def animals_page():
        return render_template("animals.html")
    @app.get("/api/status")
    def status():
        repo = repository()
        try:
            data = {**repo.dashboard_summary(), "scanning": service.is_running(), "events": list(service.events)}
            resp = jsonify(data)
            # Prevent intermediary caches (eg. ipfire) and browsers from serving
            # stale responses for this frequently-polled status endpoint.
            resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            resp.headers["Pragma"] = "no-cache"
            resp.headers["Expires"] = "0"
            return resp
        finally:
            repo.close()

    # NOTE: development test endpoint removed after SSE validation.

    @app.get('/api/scan/events')
    def scan_events():
        # SSE endpoint: stream scan events and periodic keepalive comments.
        # Ensure response not cached.
        def event_stream():
            last_index = 0
            # initially send the existing buffered events
            while True:
                # copy current events under the service lock
                with service._event_cv:
                    events = list(service.events)
                    # if there are new events since last_index, yield them
                    if len(events) > last_index:
                        for ev in events[last_index:]:
                            # build structured JSON payload containing the log and a
                            # snapshot of current status so clients can update charts
                            try:
                                repo = repository()
                                try:
                                    status_snapshot = repo.dashboard_summary()
                                finally:
                                    repo.close()
                            except Exception:
                                status_snapshot = {}
                            # compute a small progress summary so clients can show
                            # running totals and progress without extra polling
                            try:
                                video_status = status_snapshot.get('video_status', {}) if isinstance(status_snapshot, dict) else {}
                                total_videos = int(status_snapshot.get('videos') or sum(int(v) for v in video_status.values() or [0]) or 0)
                                complete = int(video_status.get('complete', 0))
                                processing = int(video_status.get('processing', 0))
                                failed = int(video_status.get('failed', 0))
                                remaining = max(0, total_videos - complete)
                                percent = round((complete / total_videos) * 100, 1) if total_videos else 0.0
                                progress = {
                                    'total': total_videos,
                                    'complete': complete,
                                    'processing': processing,
                                    'failed': failed,
                                    'remaining': remaining,
                                    'percent_complete': percent,
                                }
                                # If the log text contains an explicit "Scanning X/Y" pattern,
                                # prefer that for progress (more accurate for current scan scope).
                                import re
                                m = re.search(r"Scanning\s*(\d+)\s*[\\/\-]\s*(\d+)", ev)
                                if not m:
                                    m = re.search(r"Scanning\s*(\d+)\s*of\s*(\d+)", ev, flags=re.IGNORECASE)
                                if m:
                                    try:
                                        s_idx = int(m.group(1))
                                        s_tot = int(m.group(2))
                                        progress['complete'] = s_idx
                                        progress['total'] = s_tot
                                        progress['remaining'] = max(0, s_tot - s_idx)
                                        progress['percent_complete'] = round((s_idx / s_tot) * 100, 1) if s_tot else 0.0
                                    except Exception:
                                        pass
                                # If current_video frame info exists, include per-video progress
                                try:
                                    # Prefer parsing per-video frame progress from the raw log text
                                    # (the scanner often emits "Frame: X/Y" which is more up-to-date
                                    # than the DB snapshot). Fall back to the DB current_video fields
                                    # when the log line is not present.
                                    m_frame = re.search(r"Frame[:\s]*?(\d+)\s*[\\/\-]\s*(\d+)", ev, flags=re.IGNORECASE)
                                    if m_frame:
                                        try:
                                            cf = int(m_frame.group(1))
                                            cft = int(m_frame.group(2))
                                            progress['current_frame'] = cf
                                            progress['current_frame_total'] = cft
                                            progress['current_percent'] = round((cf / cft) * 100, 1) if cft else 0.0
                                        except Exception:
                                            # ignore parse errors and fall through to DB-based values
                                            pass
                                    else:
                                        cv = status_snapshot.get('current_video') if isinstance(status_snapshot, dict) else None
                                        if cv and cv.get('last_frame_scanned') is not None and cv.get('frame_count'):
                                            lf = int(cv.get('last_frame_scanned') or 0)
                                            fc = int(cv.get('frame_count') or 0)
                                            progress['current_frame'] = lf
                                            progress['current_frame_total'] = fc
                                            progress['current_percent'] = round((lf / fc) * 100, 1) if fc else 0.0
                                except Exception:
                                    pass
                            except Exception:
                                progress = {}
                            payload = {
                                "type": "log",
                                "text": ev,
                                "timestamp": __import__('datetime').datetime.utcnow().isoformat() + 'Z',
                                "status": status_snapshot,
                                "progress": progress,
                            }
                            import json
                            yield f"data: {json.dumps(payload)}\n\n"
                        last_index = len(events)
                    # wait for the condition or timeout for keepalive
                    service._event_cv.wait(timeout=10.0)
                # send a keepalive comment to keep proxies from closing idle connections
                yield ": keepalive\n\n"
        headers = {
            'Content-Type': 'text/event-stream',
            'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
            'Pragma': 'no-cache',
            'Expires': '0'
        }
        return Response(stream_with_context(event_stream()), headers=headers)
    @app.post('/api/scan/test-event')
    def scan_test_event():
        """Development-only helper to enqueue a test SSE event.
        Enabled only when ANIMAL_AI_ALLOW_SSE_TEST=true in the environment.
        Accepts JSON {"message": "..."} and enqueues the message via
        the same service.log(...) mechanism used by real scan events.
        Returns 404 when the feature is not enabled.
        """
        enabled = os.getenv('ANIMAL_AI_ALLOW_SSE_TEST', '').lower() == 'true'
        if not enabled:
            # hide the endpoint unless explicitly enabled
            abort(404)
        try:
            body = request.get_json(silent=True) or {}
            msg = str(body.get('message') or body.get('msg') or 'SSE test event')
            # enqueue via the existing event mechanism
            service.log(msg)
            return jsonify({'ok': True, 'message': msg})
        except Exception as exc:
            logger.exception('Test SSE endpoint failed')
            return jsonify({'error': str(exc)}), 500
    @app.post("/api/scan")
    def scan():
        body = request.get_json(silent=True) or {}
        full_rescan = bool(body.get("full_rescan"))
        fast_scan = bool(body.get("fast_scan"))
        scan_service = app.config["SCAN_SERVICE"]
        if not scan_service.start(full_rescan=full_rescan, fast_scan=fast_scan): return jsonify({"error": "A scan is already running"}), 409
        return jsonify({"started": True, "full_rescan": full_rescan, "fast_scan": fast_scan}), 202

    @app.post("/api/review/auto-accept-identities")
    def auto_accept_identities():
        try:
            body = request.get_json(silent=True) or {}
            threshold = float(body.get("threshold", AUTO_ACCEPT_IDENTITY_THRESHOLD))
            min_margin = float(body.get("min_margin", AUTO_ACCEPT_IDENTITY_MIN_MARGIN))
            limit_value = body.get("limit")
            limit = int(limit_value) if limit_value not in (None, "") else None
        except (TypeError, ValueError):
            return jsonify({"error": "Threshold, min_margin, and limit must be numeric"}), 400
        repo = repository()
        try:
            accepted = repo.auto_accept_identity_matches(
                threshold=threshold,
                min_margin=min_margin,
                limit=limit,
            )
            if accepted:
                service.log(
                    f"Batch auto-accepted {len(accepted)} identity match(es) "
                    f"at {threshold * 100:.0f}%+ with {min_margin * 100:.0f}%+ margin"
                )
            return jsonify({"ok": True, "accepted": accepted})
        finally:
            repo.close()

    @app.post("/api/review/fix-detector-mistakes")
    def fix_detector_mistakes():
        try:
            body = request.get_json(silent=True) or {}
            threshold = float(body.get("threshold", 0.85))
            min_margin = float(body.get("min_margin", AUTO_ACCEPT_IDENTITY_MIN_MARGIN))
            limit_value = body.get("limit")
            limit = int(limit_value) if limit_value not in (None, "") else None
            species_name = str(body.get("species_name", "Australian Magpie")).strip()
        except (TypeError, ValueError):
            return jsonify({"error": "Threshold, min_margin, and limit must be numeric"}), 400
        if not species_name:
            return jsonify({"error": "species_name is required"}), 400
        repo = repository()
        try:
            fixed = repo.fix_detector_mistakes_from_identity(
                species_name=species_name,
                threshold=threshold,
                min_margin=min_margin,
                limit=limit,
            )
            if fixed:
                service.log(
                    f"Fixed {len(fixed)} detector mistake(s) as {species_name} "
                    f"at {threshold * 100:.0f}%+ identity confidence"
                )
            return jsonify({"ok": True, "fixed": fixed})
        finally:
            repo.close()

    @app.get("/api/queue")
    def queue():
        repo = repository()
        try:
            exclude_labels = list(config.detection.review_exclude_labels)
            exclude_threshold = float(config.detection.review_exclude_threshold)
            items = repo.review_queue(exclude_labels=exclude_labels, exclude_threshold=exclude_threshold)
            # annotate with suggested animal match when available
            annotated = []
            for it in items:
                suggestion = repo.find_best_animal_for_detection(it['id'])
                if suggestion:
                    if suggestion.get("score", 0) >= AUTO_ACCEPT_IDENTITY_THRESHOLD:
                        repo.accept_identity_match(it["id"], suggestion)
                        service.log(
                            "Auto-accepted identity match: "
                            f"detection {it['id']} -> {suggestion.get('name') or suggestion['animal_id']} "
                            f"({suggestion['score'] * 100:.1f}%)"
                        )
                        continue
                    _annotate_suggested_species(it, suggestion)
                annotated.append(it)
            return jsonify(annotated)
        finally: repo.close()
    @app.get("/api/species")
    def species():
        repo = repository()
        try:
            return jsonify(repo.species_with_references())
        except Exception as exc:
            app.logger.exception("Species list failed")
            return jsonify({"error": str(exc) or "Unable to load species", "items": []}), 500
        finally:
            repo.close()

    @app.get("/api/species-counts")
    def species_counts():
        repo = repository()
        try: return jsonify(repo.species_counts())
        finally: repo.close()

    @app.get("/api/learning/status")
    def learning_status():
        return jsonify(learning_readiness(config))

    @app.post("/api/learning/export-confirmed")
    def learning_export_confirmed():
        try:
            exported = export_confirmed_examples(config)
            return jsonify({"ok": True, "exported": exported, "status": learning_readiness(config)})
        except Exception as exc:
            app.logger.exception("Learning export failed")
            return jsonify({"error": str(exc) or "Unable to export confirmed examples"}), 500

    @app.post("/api/learning/prepare-dataset")
    def learning_prepare_dataset():
        try:
            body = request.get_json(silent=True) or {}
            min_images = int(body.get("min_images", 2))
            dataset_root = config.root / DEFAULT_SPECIES_DATASET
            summary = prepare_species_dataset(
                config.paths.known_species_root,
                dataset_root,
                min_images=min_images,
            )
            service.log(
                f"Prepared species learning dataset: {len(summary)} species, "
                f"{sum(summary.values())} image(s)"
            )
            return jsonify(
                {
                    "ok": True,
                    "dataset": summary,
                    "dataset_path": str(dataset_root),
                    "status": learning_readiness(config, min_images=min_images),
                }
            )
        except (TypeError, ValueError) as exc:
            return jsonify({"error": str(exc) or "Unable to prepare learning dataset"}), 400
        except Exception as exc:
            app.logger.exception("Learning dataset preparation failed")
            return jsonify({"error": str(exc) or "Unable to prepare learning dataset"}), 500

    @app.get("/api/animals")
    def animals():
        repo = repository()
        try: return jsonify(repo.known_animals())
        finally: repo.close()

    @app.get("/api/magpies/export.csv")
    def export_magpies_csv():
        """Export the current human-reviewable Magpie register as CSV."""
        repo = repository()
        try:
            rows = [
                item for item in repo.known_animals()
                if str(item.get("species_name") or "").lower() == "australian magpie"
            ]
            fields = (
                "id", "name", "individual_code", "species_name", "age", "sex",
                "detections", "visits", "visit_sessions", "first_seen", "last_seen",
                "age_hint", "recognition_flags",
            )
            output = io.StringIO(newline="")
            writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                clean = dict(row)
                for key in ("age_hint", "recognition_flags"):
                    value = clean.get(key)
                    if isinstance(value, (dict, list)):
                        clean[key] = "; ".join(
                            f"{k}: {v}" for k, v in value.items()
                        ) if isinstance(value, dict) else "; ".join(map(str, value))
                writer.writerow(clean)
            response = Response(output.getvalue(), mimetype="text/csv; charset=utf-8")
            response.headers["Content-Disposition"] = "attachment; filename=magpie_register.csv"
            return response
        finally:
            repo.close()

    @app.get("/api/unclassified-birds")
    def unclassified_birds():
        repo = repository()
        try:
            limit = int(request.args.get("limit", 80))
            return jsonify(repo.unclassified_bird_detections(limit=limit))
        finally:
            repo.close()

    @app.post("/api/species/<int:species_id>/reset-to-unknown")
    def species_reset_to_unknown(species_id: int):
        body = request.get_json(silent=True) or {}
        target = str(body.get("target_species") or "Unknown Bird").strip()
        repo = repository()
        try:
            try:
                result = repo.reset_species_to_unknown(species_id, target)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            service.log(
                f"Reset {result['source_species']} learning: "
                f"{result['detections']} detection(s), {result['animals']} animal(s) -> {result['target_species']}"
            )
            return jsonify({"ok": True, **result})
        finally:
            repo.close()

    @app.get("/api/detector-mistakes")
    def detector_mistakes():
        repo = repository()
        try:
            species_name = request.args.get("species", "Australian Magpie")
            limit = int(request.args.get("limit", 24))
            items = repo.detector_mistakes(species_name=species_name, limit=limit)
            for item in items:
                item["crop_url"] = f"/media/detection/{item['id']}"
            return jsonify(items)
        finally:
            repo.close()

    @app.get("/api/animals/duplicates")
    def animal_duplicates():
        repo = repository()
        try:
            threshold = float(request.args.get("threshold", 0.88))
            return jsonify(repo.animal_duplicate_suggestions(threshold=threshold))
        except Exception as exc:
            app.logger.exception("Animal duplicate suggestions failed")
            return jsonify([])
        finally:
            repo.close()

    @app.get("/api/magpies/compare")
    def magpie_compare():
        repo = repository()
        try:
            threshold = float(request.args.get("threshold", 0.82))
            limit = int(request.args.get("limit", 10))
            suggestions = [
                item
                for item in repo.animal_duplicate_suggestions(threshold=threshold, limit=200)
                if item["species_name"] == "Australian Magpie"
            ][:limit]
            return jsonify(suggestions)
        finally:
            repo.close()

    @app.get("/api/magpies/sequential-comparisons")
    def magpie_sequential_comparisons():
        repo = repository()
        try:
            start = max(0, int(request.args.get("start", 0)))
            limit = max(1, min(50, int(request.args.get("limit", 10))))
            ignored_pairs = repo.animal_comparison_decision_pairs("different")
            magpies = sorted(
                [
                    animal
                    for animal in repo.known_animals()
                    if animal.get("species_name") == "Australian Magpie"
                ],
                key=_animal_name_sort_key,
            )
            comparisons = []
            for left, right in zip(magpies[start:], magpies[start + 1 :]):
                pair = tuple(sorted((int(left["id"]), int(right["id"]))))
                if pair in ignored_pairs:
                    continue
                comparisons.append({"left": left, "right": right, "score": None})
                if len(comparisons) >= limit:
                    break
            return jsonify(comparisons)
        finally:
            repo.close()

    @app.get("/api/animals/merge-history")
    def animal_merge_history():
        repo = repository()
        try:
            limit = int(request.args.get("limit", 8))
            return jsonify(repo.animal_merge_history(limit=limit))
        finally:
            repo.close()

    @app.post("/api/animals/merge")
    def animal_merge():
        try:
            body = request.get_json(force=True)
        except BadRequest:
            return jsonify({"error": "Request body must be valid JSON"}), 400
        try:
            keep_id = _optional_int(body.get("keep_animal_id"))
            merge_id = _optional_int(body.get("merge_animal_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Tracked animal IDs must be numeric"}), 400
        if keep_id is None or merge_id is None:
            return jsonify({"error": "Both tracked animal IDs are required"}), 400
        repo = repository()
        try:
            try:
                match_score = body.get("match_score")
                score = float(match_score) if match_score is not None else None
                moved = repo.merge_animals(keep_id, merge_id, match_score=score, method="manual")
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            rebuild_animal_embeddings(repo.connection)
            return jsonify({"ok": True, "moved_detections": moved})
        finally:
            repo.close()

    @app.post("/api/animals/mark-different")
    def animal_mark_different():
        try:
            body = request.get_json(force=True)
        except BadRequest:
            return jsonify({"error": "Request body must be valid JSON"}), 400
        try:
            left_id = _optional_int(body.get("left_animal_id"))
            right_id = _optional_int(body.get("right_animal_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "Tracked animal IDs must be numeric"}), 400
        if left_id is None or right_id is None:
            return jsonify({"error": "Both tracked animal IDs are required"}), 400
        repo = repository()
        try:
            try:
                repo.mark_animals_different(left_id, right_id)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            return jsonify({"ok": True})
        finally:
            repo.close()

    @app.post("/api/animals/<int:animal_id>/not-magpie")
    def animal_not_magpie(animal_id: int):
        body = request.get_json(silent=True) or {}
        species_name = str(body.get("species_name") or "Pied Currawong").strip()
        if not species_name:
            return jsonify({"error": "Species name is required"}), 400
        repo = repository()
        try:
            species_row = repo.connection.execute(
                "SELECT id, common_name FROM species WHERE common_name=? COLLATE NOCASE",
                (species_name,),
            ).fetchone()
            if not species_row:
                return jsonify({"error": f"Unknown species: {species_name}"}), 400
            species_id = int(species_row["id"])
            canonical_name = str(species_row["common_name"])
            with repo.connection:
                repo.connection.execute(
                    "UPDATE animals SET species_id=?, name=? WHERE id=?",
                    (species_id, f"{canonical_name} #{animal_id}", animal_id),
                )
                repo.connection.execute(
                    "UPDATE detections SET species_id=? WHERE animal_id=?",
                    (species_id, animal_id),
                )
                repo.connection.execute(
                    "DELETE FROM animal_embeddings WHERE animal_id=?",
                    (animal_id,),
                )
            rebuild_animal_embeddings(repo.connection)
            return jsonify({"ok": True, "species_id": species_id, "species_name": canonical_name})
        finally:
            repo.close()

    @app.post("/api/animals/auto-merge")
    def animal_auto_merge():
        try:
            body = request.get_json(silent=True) or {}
            threshold = float(body.get("threshold", 0.995))
            limit = int(body.get("limit", 10))
        except (TypeError, ValueError):
            return jsonify({"error": "Threshold and limit must be numeric"}), 400
        repo = repository()
        try:
            merged = repo.auto_merge_duplicate_animals(threshold=threshold, limit=limit)
            rebuild_animal_embeddings(repo.connection)
            return jsonify({"ok": True, "merged": merged})
        finally:
            repo.close()

    @app.get('/api/animals/<int:animal_id>/recent')
    def animal_recent(animal_id: int):
        repo = repository()
        try:
            limit = int(request.args.get("limit", 4))
            items = repo.animal_recent_detections(animal_id, limit=limit)
            # return detection ids and crop URLs
            return jsonify([{"id": i['id'], "crop_url": f"/media/detection/{i['id']}", "frame_number": i['frame_number'], "created_at": i['created_at']} for i in items])
        finally:
            repo.close()

    @app.get("/api/detections/<int:detection_id>")
    def detection_detail(detection_id: int):
        repo = repository()
        try:
            item = repo.detection_detail(detection_id)
            if item is None:
                abort(404)
            suggestion = repo.find_best_animal_for_detection(detection_id)
            if suggestion:
                _annotate_suggested_species(item, suggestion)
            return jsonify(item)
        finally:
            repo.close()

    @app.post("/api/detections/<int:detection_id>/review")
    def review(detection_id: int):
        try:
            body = request.get_json(force=True)
        except BadRequest:
            return jsonify({"error": "Request body must be valid JSON"}), 400
        try:
            animal_id = _optional_int(body.get("animal_id"))
            species_id = _optional_int(body.get("species_id"))
        except (TypeError, ValueError):
            return jsonify({"error": "species_id and animal_id must be numeric when provided"}), 400
        accepted = bool(body.get("accepted"))
        repo = repository()
        try:
            try:
                repo.review_detection(
                    detection_id,
                    species_id,
                    accepted,
                    str(body.get("reviewer", "local user")),
                    str(body.get("note", "")),
                    animal_id,
                    _optional_text(body.get("individual_code")),
                    _optional_text(body.get("age")),
                    _optional_text(body.get("sex")),
                )
                if accepted and species_id is not None:
                    species_row = repo.connection.execute(
                        "SELECT common_name FROM species WHERE id=?",
                        (species_id,),
                    ).fetchone()
                    if species_row:
                        try:
                            source = repo.detection_crop(detection_id)
                            _copy_detection_to_known_species(
                                source,
                                config.paths.known_species_root,
                                species_row["common_name"],
                                detection_id,
                            )
                        except FileNotFoundError:
                            app.logger.warning("Reviewed detection %s has no crop to export", detection_id)
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
            except Exception as exc:
                app.logger.exception("Review save failed for detection %s", detection_id)
                return jsonify({"error": str(exc) or "Unable to save the review"}), 500
            return jsonify({"ok": True})
        finally: repo.close()
    @app.get("/media/detection/<int:detection_id>")
    def detection_media(detection_id: int):
        repo = repository()
        try: path = repo.detection_crop(detection_id)
        finally: repo.close()
        if not path.is_file(): abort(404)
        return send_file(path)
    @app.get("/media/reference")
    def reference_media():
        path = Path(request.args.get("path", "")).resolve()
        root = config.paths.known_species_root.resolve()
        if root not in path.parents or not path.is_file(): abort(404)
        return send_file(path)
    @app.post("/api/detections/<int:detection_id>/reference")
    def add_reference(detection_id: int):
        try:
            body = request.get_json(force=True)
        except BadRequest:
            return jsonify({"error": "Request body must be valid JSON"}), 400
        species_name = str(body.get("species_name", "")).strip()
        species_id = _optional_int(body.get("species_id"))
        if not species_name and species_id is None:
            return jsonify({"error": "species_name or species_id is required"}), 400
        repo = repository()
        try:
            if not species_name and species_id is not None:
                row = repo.connection.execute(
                    "SELECT common_name FROM species WHERE id=?",
                    (species_id,),
                ).fetchone()
                if not row:
                    return jsonify({"error": "Unknown species_id"}), 400
                species_name = str(row["common_name"])
            source = repo.detection_crop(detection_id)
        except FileNotFoundError:
            return jsonify({"error": "Detection crop was not found"}), 404
        finally:
            repo.close()
        _copy_detection_to_known_species(source, config.paths.known_species_root, species_name, detection_id)
        return jsonify({"ok": True})
    return app


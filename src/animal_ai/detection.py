"""Correctness-first initial video-to-detection pipeline.

It runs synchronously so database ownership and shutdown are explicit. Batching and
parallel decode can be added after profiling against this baseline.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import cv2
import torch
from ultralytics import YOLO

from animal_ai.config import AppConfig, ScanFilter
from animal_ai.storage.repository import RegistryRepository


def box_iou(left: tuple[int, int, int, int], right: tuple[int, int, int, int]) -> float:
    x1 = max(left[0], right[0])
    y1 = max(left[1], right[1])
    x2 = min(left[2], right[2])
    y2 = min(left[3], right[3])
    intersection = max(0, x2 - x1) * max(0, y2 - y1)
    if intersection <= 0:
        return 0.0
    left_area = max(0, left[2] - left[0]) * max(0, left[3] - left[1])
    right_area = max(0, right[2] - right[0]) * max(0, right[3] - right[1])
    union = left_area + right_area - intersection
    return intersection / union if union else 0.0


def _matches_scan_filter(path: Path, scan_filter: ScanFilter, today: date | None = None) -> bool:
    modified = datetime.fromtimestamp(path.stat().st_mtime)
    current_date = today or date.today()
    if scan_filter.modified_date == "today" and modified.date() != current_date:
        return False
    if scan_filter.modified_date == "yesterday" and modified.date() != current_date - timedelta(days=1):
        return False
    if scan_filter.start_hour is not None and modified.hour < scan_filter.start_hour:
        return False
    if scan_filter.end_hour is not None and modified.hour >= scan_filter.end_hour:
        return False
    return True


def discover_videos(
    roots: tuple[Path, ...],
    extensions: frozenset[str],
    scan_filter: ScanFilter = ScanFilter(),
) -> Iterator[Path]:
    """Yield unique, sorted files without following links outside configured roots."""
    found: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            print(f"Skipping unavailable input folder: {root}")
            continue
        for path in root.rglob("*"):
            if (
                path.is_file()
                and path.suffix.lower() in extensions
                and _matches_scan_filter(path, scan_filter)
            ):
                found.add(path.resolve())
    yield from sorted(found, key=lambda item: str(item).lower())


class VideoDetector:
    def __init__(
        self,
        config: AppConfig,
        repository: RegistryRepository,
        event: Callable[[str], None] | None = None,
        force_rescan: bool = False,
        preserve_confirmed: bool = False,
    ):
        self.config = config
        self.repository = repository
        self.force_rescan = force_rescan
        self.preserve_confirmed = preserve_confirmed
        requested = config.detection.device
        self.device = "cuda" if requested == "auto" and torch.cuda.is_available() else requested
        if self.device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA was requested but is unavailable")
        self.model = YOLO(str(config.paths.model))
        self.model_name = config.paths.model.name
        self.output_root = config.paths.output_root
        self.event = event or (lambda message: None)
        self._recent_detections: list[tuple[int, str, tuple[int, int, int, int]]] = []

    def device_description(self) -> str:
        if self.device == "cuda" and torch.cuda.is_available():
            return f"cuda ({torch.cuda.get_device_name(0)})"
        return self.device

    def process_all(self) -> tuple[int, int]:
        videos = list(
            discover_videos(
                self.config.input_roots,
                self.config.video_extensions,
                self.config.scan_filter,
            )
        )
        detections = 0
        for index, video in enumerate(videos, start=1):
            self.event(f"Scanning {index}/{len(videos)}: {video.name}")
            try:
                detections += self.process_video(video)
            except Exception as exc:
                self.event(f"Skipped failed video {video.name}: {exc}")
        return len(videos), detections

    def process_video(self, video: Path) -> int:
        capture = cv2.VideoCapture(str(video))
        if not capture.isOpened():
            raise RuntimeError(f"Cannot open video: {video}")
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        video_id, complete, resume_frame = self.repository.register_video(
            video,
            fps,
            frame_count,
            force_rescan=self.force_rescan,
            preserve_confirmed=self.preserve_confirmed,
        )
        if complete:
            self.event(f"Already complete: {video.name}")
            capture.release()
            return 0
        if resume_frame > 0:
            # Resume from the first unprocessed frame after the last saved checkpoint.
            capture.set(cv2.CAP_PROP_POS_FRAMES, resume_frame)
            self.event(f"Resuming {video.name} from frame {resume_frame + 1}")
        count = 0
        frame_number = resume_frame
        pending: list[tuple[int, object]] = []
        progress_interval = max(1, self.config.detection.frame_stride * self.config.detection.batch_size)
        self._recent_detections = []
        try:
            while True:
                ok, frame = capture.read()
                if not ok:
                    break
                frame_number += 1
                if frame_number % progress_interval == 0:
                    self.repository.update_video_progress(video_id, frame_number)
                if frame_number % self.config.detection.frame_stride:
                    continue
                pending.append((frame_number, frame))
                if len(pending) >= self.config.detection.batch_size:
                    count += self._detect_batch(video_id, video, fps, pending)
                    pending = []
            if pending:
                count += self._detect_batch(video_id, video, fps, pending)
            self.repository.finish_video(video_id, last_frame_scanned=frame_number)
            return count
        except Exception as exc:
            self.repository.finish_video(video_id, str(exc), last_frame_scanned=frame_number)
            raise
        finally:
            capture.release()

    def _detect_frame(self, video_id: int, video: Path, frame_number: int, fps: float, frame) -> int:
        return self._detect_batch(video_id, video, fps, [(frame_number, frame)])

    def _detect_batch(self, video_id: int, video: Path, fps: float, frames: list[tuple[int, object]]) -> int:
        results = self.model.predict(
            [frame for _, frame in frames],
            device=self.device,
            conf=self.config.detection.confidence,
            iou=self.config.detection.iou,
            imgsz=self.config.detection.image_size,
            verbose=False,
        )
        saved = 0
        for (frame_number, frame), result in zip(frames, results, strict=True):
            candidates: list[tuple[str, float, tuple[int, int, int, int]]] = []
            for box in result.boxes:
                label = str(result.names[int(box.cls.item())]).lower()
                if label not in self.config.detection.labels:
                    continue
                confidence = float(box.conf.item())
                x1, y1, x2, y2 = (int(value) for value in box.xyxy[0].tolist())
                bbox = (x1, y1, x2, y2)
                if not self._good_box(frame, bbox):
                    continue
                candidates.append((label, confidence, bbox))
            candidates.sort(key=lambda item: item[1], reverse=True)
            accepted: list[tuple[str, float, tuple[int, int, int, int]]] = []
            for label, confidence, bbox in candidates:
                if any(label == existing_label and box_iou(bbox, existing_bbox) >= self.config.detection.duplicate_iou for existing_label, _, existing_bbox in accepted):
                    continue
                if self._is_recent_duplicate(frame_number, label, bbox):
                    continue
                accepted.append((label, confidence, bbox))
            for label, confidence, bbox in accepted:
                crop_path = self._save_crop(video, frame_number, label, confidence, frame, bbox)
                self.repository.record_detection(video_id, frame_number, frame_number / fps if fps else None, label, confidence, bbox, str(crop_path) if crop_path else None, self.model_name)
                self._recent_detections.append((frame_number, label, bbox))
                saved += 1
            window = self.config.detection.duplicate_frame_window
            self._recent_detections = [item for item in self._recent_detections if frame_number - item[0] <= window]
        return saved

    def _good_box(self, frame, bbox: tuple[int, int, int, int]) -> bool:
        x1, y1, x2, y2 = bbox
        height, width = frame.shape[:2]
        box_width = max(0, min(width, x2) - max(0, x1))
        box_height = max(0, min(height, y2) - max(0, y1))
        if box_width < self.config.detection.min_box_side_px or box_height < self.config.detection.min_box_side_px:
            return False
        return (box_width * box_height) / max(1, width * height) >= self.config.detection.min_box_area_ratio

    def _is_recent_duplicate(self, frame_number: int, label: str, bbox: tuple[int, int, int, int]) -> bool:
        window = self.config.detection.duplicate_frame_window
        if window <= 0:
            return False
        return any(
            frame_number - recent_frame <= window
            and label == recent_label
            and box_iou(bbox, recent_bbox) >= self.config.detection.duplicate_iou
            for recent_frame, recent_label, recent_bbox in self._recent_detections
        )

    def _save_crop(self, video: Path, frame_number: int, label: str, confidence: float, frame, bbox: tuple[int, int, int, int]) -> Path | None:
        x1, y1, x2, y2 = bbox; height, width = frame.shape[:2]
        padding = self.config.detection.crop_padding_ratio
        if padding:
            box_width = x2 - x1
            box_height = y2 - y1
            x_pad = int(box_width * padding)
            y_pad = int(box_height * padding)
            x1 -= x_pad
            y1 -= y_pad
            x2 += x_pad
            y2 += y_pad
        x1, y1, x2, y2 = max(0, x1), max(0, y1), min(width, x2), min(height, y2)
        if x2 <= x1 or y2 <= y1:
            return None
        date = datetime.now(UTC).strftime("%Y-%m-%d")
        folder = self.output_root / "detections" / label / date
        folder.mkdir(parents=True, exist_ok=True)
        filename = folder / f"{video.stem}_{frame_number:08d}_{confidence:.2f}.jpg"
        crop = frame[y1:y2, x1:x2]
        if not cv2.imwrite(str(filename), crop, [cv2.IMWRITE_JPEG_QUALITY, self.config.detection.jpeg_quality]):
            raise OSError(f"Could not write crop: {filename}")
        return filename


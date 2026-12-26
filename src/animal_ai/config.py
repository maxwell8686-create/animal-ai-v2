"""Typed configuration loaded from YAML; no filesystem writes occur on import."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml


@dataclass(frozen=True)
class Paths:
    database: Path
    output_root: Path
    known_species_root: Path
    model: Path


@dataclass(frozen=True)
class DetectionSettings:
    device: Literal["auto", "cpu", "cuda"] = "auto"
    confidence: float = 0.5
    image_size: int = 640
    batch_size: int = 4
    frame_stride: int = 3
    jpeg_quality: int = 90
    iou: float = 0.45
    min_box_side_px: int = 12
    min_box_area_ratio: float = 0.0004
    duplicate_iou: float = 0.82
    duplicate_frame_window: int = 9
    crop_padding_ratio: float = 0.15
    labels: tuple[str, ...] = ("bird", "cat", "dog", "possum")
    # Detections with these label substrings and confidence >= review_exclude_threshold
    # will be excluded from the human review queue.
    review_exclude_threshold: float = 0.9
    review_exclude_labels: tuple[str, ...] = ("magpie",)


@dataclass(frozen=True)
class ScanFilter:
    modified_date: Literal["any", "today", "yesterday"] = "any"
    start_hour: int | None = None
    end_hour: int | None = None


@dataclass(frozen=True)
class AppConfig:
    root: Path
    input_roots: tuple[Path, ...]
    video_extensions: frozenset[str]
    paths: Paths
    detection: DetectionSettings
    scan_filter: ScanFilter


def load_config(filename: str | Path) -> AppConfig:
    """Load config paths relative to the project root (parent of ``configs``)."""
    config_path = Path(filename).resolve()
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    root = config_path.parent.parent
    path_data = raw.get("paths", {})
    detection = raw.get("detection", {})
    scan_filter_data = raw.get("scan_filter", {})

    def local(value: str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else root / path

    labels = tuple(str(label).lower() for label in detection.get("labels", []))
    settings = DetectionSettings(
        device=detection.get("device", "auto"),
        confidence=float(detection.get("confidence", 0.5)),
        image_size=int(detection.get("image_size", 640)),
        batch_size=max(1, int(detection.get("batch_size", DetectionSettings.batch_size))),
        frame_stride=max(1, int(detection.get("frame_stride", 3))),
        jpeg_quality=min(100, max(1, int(detection.get("jpeg_quality", 90)))),
        iou=float(detection.get("iou", DetectionSettings.iou)),
        min_box_side_px=max(1, int(detection.get("min_box_side_px", DetectionSettings.min_box_side_px))),
        min_box_area_ratio=max(0.0, float(detection.get("min_box_area_ratio", DetectionSettings.min_box_area_ratio))),
        duplicate_iou=min(1.0, max(0.0, float(detection.get("duplicate_iou", DetectionSettings.duplicate_iou)))),
        duplicate_frame_window=max(0, int(detection.get("duplicate_frame_window", DetectionSettings.duplicate_frame_window))),
        crop_padding_ratio=max(0.0, float(detection.get("crop_padding_ratio", DetectionSettings.crop_padding_ratio))),
        labels=labels or DetectionSettings.labels,
        review_exclude_threshold=float(detection.get("review_exclude_threshold", DetectionSettings.review_exclude_threshold)),
        review_exclude_labels=tuple(str(l).lower() for l in detection.get("review_exclude_labels", DetectionSettings.review_exclude_labels)),
    )
    extensions = frozenset(str(item).lower() for item in raw.get("video_extensions", []))
    if not extensions:
        raise ValueError("video_extensions must not be empty")
    scan_filter = ScanFilter(
        modified_date=str(scan_filter_data.get("modified_date", ScanFilter.modified_date)).lower(),
        start_hour=(
            None
            if scan_filter_data.get("start_hour") is None
            else min(23, max(0, int(scan_filter_data["start_hour"])))
        ),
        end_hour=(
            None
            if scan_filter_data.get("end_hour") is None
            else min(24, max(1, int(scan_filter_data["end_hour"])))
        ),
    )
    if scan_filter.modified_date not in {"any", "today", "yesterday"}:
        raise ValueError("scan_filter.modified_date must be one of: any, today, yesterday")
    return AppConfig(root, tuple(local(str(item)) for item in raw.get("input_roots", [])), extensions, Paths(local(str(path_data.get("database", "data/animal_ai.db"))), local(str(path_data.get("output_root", "data/output"))), local(str(path_data.get("known_species_root", "data/known_species"))), local(str(path_data.get("model", "models/yolov8n.pt")))), settings, scan_filter)


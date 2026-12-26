from pathlib import Path
from types import SimpleNamespace

from animal_ai.detection import VideoDetector


def test_process_all_skips_failed_video(monkeypatch):
    detector = object.__new__(VideoDetector)
    detector.config = SimpleNamespace(input_roots=(), video_extensions=frozenset(), scan_filter=object())
    events = []
    detector.event = events.append

    videos = [Path("bad.mp4"), Path("good.mp4")]
    monkeypatch.setattr("animal_ai.detection.discover_videos", lambda *args: iter(videos))

    def process_video(video):
        if video.name == "bad.mp4":
            raise RuntimeError("broken stream")
        return 3

    detector.process_video = process_video

    assert detector.process_all() == (2, 3)
    assert any("Skipped failed video bad.mp4" in event for event in events)


def test_device_description_reports_cuda_name(monkeypatch):
    detector = object.__new__(VideoDetector)
    detector.device = "cuda"
    monkeypatch.setattr("animal_ai.detection.torch.cuda.is_available", lambda: True)
    monkeypatch.setattr("animal_ai.detection.torch.cuda.get_device_name", lambda index: "Test GPU")

    assert detector.device_description() == "cuda (Test GPU)"


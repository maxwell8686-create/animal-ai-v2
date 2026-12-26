from animal_ai.config import load_config, DetectionSettings, AppConfig
from animal_ai.storage.repository import RegistryRepository
from animal_ai.detection import discover_videos, VideoDetector
import traceback


def main():
    cfg = load_config('configs/development.yaml')
    # Force CPU for this run
    d = DetectionSettings(device='cpu', confidence=cfg.detection.confidence, image_size=cfg.detection.image_size, frame_stride=cfg.detection.frame_stride, jpeg_quality=cfg.detection.jpeg_quality, labels=tuple(cfg.detection.labels), review_exclude_threshold=cfg.detection.review_exclude_threshold, review_exclude_labels=tuple(cfg.detection.review_exclude_labels))
    cfg2 = AppConfig(cfg.root, cfg.input_roots, cfg.video_extensions, cfg.paths, d, cfg.scan_filter)
    repo = RegistryRepository(cfg2.paths.database)
    vd = VideoDetector(cfg2, repo, event=lambda m: print('[EVENT]', m))
    try:
        # Ensure model uses CPU
        try:
            vd.model.args.device = 'cpu'
        except Exception:
            pass
        videos = list(discover_videos(cfg2.input_roots, cfg2.video_extensions, cfg2.scan_filter))
        print('Total discovered videos:', len(videos))
        for v in videos[:5]:
            print('\n--- Processing:', v)
            try:
                saved = vd.process_video(v)
                print('Saved detections:', saved)
            except Exception as e:
                print('Error processing', v, e)
                traceback.print_exc()
    finally:
        repo.close()


if __name__ == '__main__':
    main()


from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from spatial_3d_server.config import ServerConfig  # noqa: E402
from spatial_3d_server.dependencies import install_source, NUNIF  # noqa: E402
from spatial_3d_server.pipeline.engine import PHOTO_MODELS, Spatial3DEngine, _DEPTH_HF_MAP  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--photo", choices=PHOTO_MODELS)
    args = parser.parse_args()
    cfg = ServerConfig()
    cfg.ensure_dirs()
    if cfg.conversion_error:
        raise RuntimeError(cfg.conversion_error)
    print(f"Downloading and verifying nunif at {NUNIF.revision} ...", flush=True)
    install_source(NUNIF, cfg.nunif_dir)
    engine = Spatial3DEngine(cfg)
    if args.photo:
        print(f"DOWNLOAD_START photo {args.photo}", flush=True)
        engine.prepare_photo_assets(args.photo)
        print(f"DOWNLOAD_DONE verified photo model {args.photo} and stereo weights", flush=True)
        return
    engine.ensure_loaded()
    # Low-memory video profiles can share a V2 file with the photo model.
    # Record that the user prepared the video components as well.
    if cfg.depth_model.startswith("Any_V2_"):
        (Path(engine._hub_model_dir) / "video-depth.txt").write_text(_DEPTH_HF_MAP[cfg.depth_model][1], "ascii")
    print(f"Bootstrap complete on {engine.gpu_name}: {engine.pipeline_description}")


if __name__ == "__main__":
    main()

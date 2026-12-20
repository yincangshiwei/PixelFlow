"""A02 离线对照。仅在临时目录生成副本，按原图分别核验字节、画面和近似分组。"""
from collections import Counter
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image

from memory_usage import peak_mib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from engine.adapters.state import current_version
from engine.adapters.transparent import load_source
from engine.domain.output import OutputSource
from engine.features.dedupe import analyze


def prepare(root):
    files = sorted((ROOT / "docs/images").glob("*.png")) + [ROOT / "resources/installer/aperture.jpg"]
    paths = []
    for i, path in enumerate(files):
        folder = root / str(i)
        folder.mkdir()
        with load_source(path) as rgba:
            image = rgba.convert("RGB")
            image.save(folder / "base.png")
            (folder / "copy.png").write_bytes((folder / "base.png").read_bytes())
            image.save(folder / "render.bmp")
            image.resize((image.width // 2, image.height // 2), Image.Resampling.LANCZOS).save(folder / "small.png")
            image.save(folder / "export.jpg", quality=72)
        paths.extend(folder / name for name in ("base.png", "copy.png", "render.bmp", "small.png", "export.jpg"))
    return [OutputSource(str(i), str(path), source_version=current_version(path)) for i, path in enumerate(paths)]


def verify(rows):
    assert not any(r.get("error") for r in rows)
    mixed = 0
    for i in range(0, len(rows), 5):
        group = rows[i:i + 5]
        assert group[1]["match"] == "file" and group[2]["match"] == "pixels"
        assert [r["keep"] for r in group] == [True, False, False, True, True]
        mixed += sum(bool(r.get("peer")) and int(r["peer"]) // 5 != i // 5 for r in group)
    return dict(Counter(r["match"] for r in rows)), mixed


def main():
    with TemporaryDirectory() as temp:
        sources = prepare(Path(temp).resolve())
        print(len(sources), "inputs")
        for opts in (dict(similar=False), dict(threshold=96), dict(threshold=98)):
            timings = []
            for _ in range(3):
                start = perf_counter()
                stamps = []

                def track(done, total):
                    if done * 2 == total and not stamps:
                        stamps.append(perf_counter())

                rows = analyze("dedupe", sources, opts, track)
                end = perf_counter()
                timings.append((stamps[0] - start, end - stamps[0], end - start))
                counts, mixed = verify(rows)
            print(opts, counts, "cross-source links", mixed, "extract/compare/total milliseconds",
                  [round(median(values) * 1000, 2) for values in zip(*timings)])
        print("peak MiB including samples", peak_mib())


if __name__ == "__main__":
    main()

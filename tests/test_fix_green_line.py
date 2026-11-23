import importlib.util
import json
import pathlib

spec = importlib.util.spec_from_file_location(
    "fix_green_line", pathlib.Path(__file__).parent.parent / "scripts" / "fix_green_line.py"
)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def test_source_for_movie_tv_and_extras(tmp_path):
    lib = tmp_path / "library/movies/M (2000)"
    lib.mkdir(parents=True)
    enc = {"file": "M (2000).mkv", "src": "t1", "crop": "0/70/0/70"}
    (lib / "validation.json").write_text(json.dumps({"encodes": [enc]}))
    src = tmp_path / "lossless/movies/M (2000)/M (2000)_t01.mkv"
    src.parent.mkdir(parents=True)
    src.touch()
    ep = tmp_path / "lossless/tv/S (2010)/S (2010)_S01E02.mkv"
    ep.parent.mkdir(parents=True)
    ep.touch()

    assert g.source_for(lib / "M (2000).mkv", tmp_path) == (src, (0, 70, 0, 70))
    tv = tmp_path / "library/tv/S (2010)/Season 01/S (2010) - S01E02.mkv"
    assert g.source_for(tv, tmp_path) == (ep, None)
    assert g.source_for(lib / "extras/M (2000) - Extra 01.mkv", tmp_path) is None

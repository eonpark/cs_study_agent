from pathlib import Path

import pytest
import yaml

from study_mcp import curriculum, db
from study_mcp.curriculum import CurriculumError

REAL_FILE = Path(__file__).parents[2] / "curriculum" / "topics.yaml"


def write(tmp_path, *topics, areas=("os", "db")):
    """topics: (id, [prereqs]) pairs."""
    path = tmp_path / "topics.yaml"
    data = {
        "areas": {a: a.upper() for a in areas},
        "topics": [{"id": i, "title": i, "level": 1, "prereqs": p, "description": "d"} for i, p in topics],
    }
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_real_curriculum_is_valid():
    loaded = curriculum.load(REAL_FILE)
    levels = {t.id: t.level for t in loaded.topics}
    assert len(levels) == 49
    assert {t.area for t in loaded.topics} == set(loaded.areas)
    assert all(levels[p] <= t.level for t in loaded.topics for p in t.prereqs)


def test_cycle_is_rejected_with_its_path(tmp_path):
    path = write(tmp_path, ("os.a", ["os.c"]), ("os.b", ["os.a"]), ("os.c", ["os.b"]))
    with pytest.raises(CurriculumError, match="cycle") as exc:
        curriculum.load(path)
    assert all(i in str(exc.value) for i in ("os.a", "os.b", "os.c"))


def test_diamond_is_not_a_cycle(tmp_path):
    path = write(tmp_path, ("os.a", []), ("os.b", ["os.a"]), ("os.c", ["os.a"]), ("db.d", ["os.b", "os.c"]))
    assert len(curriculum.load(path).topics) == 4


@pytest.mark.parametrize(
    ("topics", "message"),
    [
        ([("os.a", ["os.a"])], "itself"),
        ([("os.a", ["os.nope"])], "unknown prerequisite 'os.nope'"),
        ([("os.a", []), ("os.a", [])], "duplicate id: os.a"),
        ([("net.a", [])], "unknown area 'net'"),
        ([("os.a", []), ("os.b", ["os.a", "os.a"])], "listed twice"),
        ([("NoArea", [])], "cannot load"),
        ([], "cannot load"),
    ],
)
def test_invalid_files_are_rejected(tmp_path, topics, message):
    with pytest.raises(CurriculumError, match=message):
        curriculum.load(write(tmp_path, *topics))


def test_missing_file_is_rejected(tmp_path):
    with pytest.raises(CurriculumError, match="cannot load"):
        curriculum.load(tmp_path / "nope.yaml")


def test_sync_updates_and_deactivates_but_keeps_rows(tmp_path):
    path = tmp_path / "study.db"
    db.init_db(path)
    first = curriculum.load(write(tmp_path, ("os.a", []), ("os.b", ["os.a"])))
    second = curriculum.load(write(tmp_path, ("db.c", []), ("os.a", ["db.c"])))
    for c in (first, second):
        with db.transaction(path) as conn:
            curriculum.sync(conn, c)
    with db.reading(path) as conn:
        rows = {r["id"]: (r["active"], r["ord"]) for r in conn.execute("SELECT * FROM topics")}
        edges = [tuple(r) for r in conn.execute("SELECT * FROM prerequisites")]
    assert rows["db.c"] == (1, 0) and rows["os.a"] == (1, 1) and rows["os.b"][0] == 0
    assert edges == [("os.a", "db.c")]

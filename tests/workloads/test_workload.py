from pathlib import Path

from engine.runtime.workload import load_workload


ROOT = Path(__file__).resolve().parents[2]


def test_load_workload_resolves_name_and_expands_commands() -> None:
    spec = load_workload("kvstore")

    assert spec.root == ROOT / "workloads" / "kvstore"
    assert spec.name == "kvstore"
    assert spec.unit_command[0]
    assert spec.probe_command("kv.batch_write.atomic")[3] == "kv.batch_write.atomic"


def test_slug_hidden_files_are_not_seeded(tmp_path: Path) -> None:
    spec = load_workload("slug")
    destination = tmp_path / "seed"

    spec.seed(destination)

    assert (destination / "slug.py").exists()
    assert not ({path.name for path in destination.iterdir()} & set(spec.hidden))

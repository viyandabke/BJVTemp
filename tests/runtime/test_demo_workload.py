from pathlib import Path

from scripts import demo_run


def test_demo_request_defaults_to_kvstore_workload() -> None:
    args = demo_run.parse_args([])

    assert args.workload == "kvstore"
    assert args.teams == "team-infra,team-performance"
    assert demo_run.build_request(args).workload == "kvstore"


def test_demo_defaults_teams_from_selected_workload() -> None:
    args = demo_run.parse_args(["--workload", "slug"])

    assert demo_run.build_request(args).team_ids == ["team-api", "team-quality"]
    assert "kvstore" not in demo_run.build_request(args).objective.lower()


def test_demo_runtime_uses_selected_workload(tmp_path: Path) -> None:
    slug = Path(__file__).parents[2] / "workloads" / "slug"
    args = demo_run.parse_args(["--workload", str(slug), "--no-memory"])

    assert demo_run.build_request(args).workload == str(slug)
    store, _memory, controller = demo_run.build_runtime(
        tmp_path,
        no_memory=True,
        workload=args.workload,
    )
    try:
        assert controller.evaluator.workload.name == "slug"
        assert controller.workload_source == controller.evaluator.workload.root
    finally:
        store.close()


def test_demo_runtime_scopes_evaluator_to_the_run_project(tmp_path: Path) -> None:
    # run-2108a8931a90: --project was ignored by the evaluator, so its discoveries were scoped to
    # local-project and impact analysis matched no candidate in the requested project.
    args = demo_run.parse_args(["--project", "demo-project", "--no-memory"])
    store, _memory, controller = demo_run.build_runtime(tmp_path, no_memory=True, project_id=args.project)
    try:
        assert controller.evaluator.project_id == demo_run.build_request(args).project_id == "demo-project"
    finally:
        store.close()

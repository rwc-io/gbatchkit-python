from pathlib import Path

import gbatchkit
from gbatchkit import inputs, jobs, types


def test_version_is_exposed():
    assert isinstance(gbatchkit.__version__, str)
    assert gbatchkit.__version__ != ""


def test_top_level_exports_and_all():
    expected_exports = {
        "__version__",
        "ComputeConfig",
        "ContainerRunnable",
        "DependencyType",
        "JobDependencies",
        "NetworkInterfaceConfig",
        "Runnable",
        "ServiceAccountConfig",
        "assign_task_files",
        "create_standard_job",
        "get_task_arguments",
        "parse_compute_config",
        "prepare_multitask_job",
        "submit_job",
        "write_task_files",
        "write_tasks",
    }
    assert set(gbatchkit.__all__) == expected_exports

    for symbol in expected_exports:
        assert hasattr(gbatchkit, symbol)

    assert gbatchkit.create_standard_job is jobs.create_standard_job
    assert gbatchkit.submit_job is jobs.submit_job
    assert gbatchkit.prepare_multitask_job is jobs.prepare_multitask_job
    assert gbatchkit.assign_task_files is jobs.assign_task_files
    assert gbatchkit.write_task_files is jobs.write_task_files
    assert gbatchkit.write_tasks is jobs.write_tasks
    assert gbatchkit.get_task_arguments is inputs.get_task_arguments
    assert gbatchkit.ComputeConfig is types.ComputeConfig
    assert gbatchkit.ContainerRunnable is types.ContainerRunnable
    assert gbatchkit.DependencyType is types.DependencyType
    assert gbatchkit.JobDependencies is types.JobDependencies
    assert gbatchkit.NetworkInterfaceConfig is types.NetworkInterfaceConfig
    assert gbatchkit.Runnable is types.Runnable
    assert gbatchkit.ServiceAccountConfig is types.ServiceAccountConfig
    assert gbatchkit.parse_compute_config is types.parse_compute_config


def test_py_typed_marker_exists():
    py_typed = Path(gbatchkit.__file__).parent / "py.typed"
    assert py_typed.is_file()

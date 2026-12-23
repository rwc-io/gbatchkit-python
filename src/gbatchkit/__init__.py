from importlib.metadata import PackageNotFoundError, version

from gbatchkit.inputs import get_task_arguments
from gbatchkit.jobs import (
    assign_task_files,
    create_standard_job,
    prepare_multitask_job,
    submit_job,
    write_task_files,
    write_tasks,
)
from gbatchkit.types import (
    ComputeConfig,
    ContainerRunnable,
    DependencyType,
    JobDependencies,
    NetworkInterfaceConfig,
    Runnable,
    ServiceAccountConfig,
    parse_compute_config,
)

try:
    __version__ = version("gbatchkit")
except PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = [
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
]

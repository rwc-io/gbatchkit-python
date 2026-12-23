import json
import math
import posixpath
import re
import warnings
from collections.abc import Mapping
from pathlib import PurePosixPath
from typing import List, Optional, Tuple, TypeVar, Union

import google.auth
import google.auth.exceptions
import smart_open
from google.cloud import batch_v1, batch_v1alpha, storage

from gbatchkit.types import (
    ComputeConfig,
    ContainerRunnable,
    DependencyType,
    JobDependencies,
    NetworkInterfaceConfig,
    Runnable,
    ServiceAccountConfig,
)

TaskArgsType = TypeVar("TaskArgsType")

BATCH_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


def _resolve_credentials(credentials=None, project=None):
    """Returns (credentials, project).

    `credentials` may be a Credentials object, a parsed credentials JSON dict,
    or None for Application Default Credentials.
    """
    adc_error = None
    if credentials is None:
        try:
            creds, creds_project = google.auth.default(scopes=BATCH_SCOPES)
        except google.auth.exceptions.DefaultCredentialsError as err:
            # Keep going if a project was given (matches the previous behaviour; the client
            # library will retry ADC itself). Otherwise we report this error below.
            adc_error = err
            creds, creds_project = None, None
    elif isinstance(credentials, dict):
        with warnings.catch_warnings():
            warnings.filterwarnings(
                "ignore",
                category=DeprecationWarning,
                message=".*load_credentials_from_dict.*",
            )
            creds, creds_project = google.auth.load_credentials_from_dict(
                credentials, scopes=BATCH_SCOPES
            )
    else:
        creds_project = getattr(credentials, "project_id", None) or getattr(
            credentials, "quota_project_id", None
        )
        creds = credentials

    resolved = project or creds_project
    if not resolved:
        if adc_error is not None:
            raise ValueError(
                f"Could not determine project: Application Default Credentials lookup failed "
                f"({adc_error}). Run `gcloud auth application-default login`, or pass "
                "credentials= (and project=) explicitly."
            ) from adc_error
        raise ValueError(
            "Could not determine project. Pass project= explicitly, or supply "
            "credentials that carry one."
        )
    return creds, resolved


def submit_job(
    job: dict,
    job_id: str,
    region: str,
    project: Optional[str] = None,
    credentials: Optional[Union[google.auth.credentials.Credentials, dict]] = None,
) -> Union[batch_v1.Job, batch_v1alpha.Job]:
    """
    Submit a job to the Batch service.
    """
    if not job:
        raise ValueError("Job definition is empty")
    if not job_id or len(job_id) > 63:
        raise ValueError("Job ID must be 1-63 characters")
    if not region:
        raise ValueError("Region is required")

    creds, resolved_project = _resolve_credentials(
        credentials=credentials, project=project
    )

    api = batch_v1alpha if job.get("dependencies") else batch_v1

    client_kwargs = {}
    if creds is not None:
        client_kwargs["credentials"] = creds

    client = api.BatchServiceClient(**client_kwargs)
    request = api.CreateJobRequest(
        parent=f"projects/{resolved_project}/locations/{region}",
        job_id=job_id,
        job=api.Job.from_json(json.dumps(job)),
    )
    return client.create_job(request=request)


_TASK_NAME_PATTERN = re.compile(r"[A-Za-z0-9_.-]+")

TaskFiles = List[Tuple[str, list]]


def _validate_task_file_name(name: object, label: str = "task file name") -> None:
    if (
        not isinstance(name, str)
        or not _TASK_NAME_PATTERN.fullmatch(name)
        or not name.strip(".")
    ):
        raise ValueError(
            f"Invalid {label} {name!r}: only letters, digits, "
            "'_', '.' and '-' are allowed, and name cannot consist only of '.'"
        )


def assign_task_files(
    job: dict,
    working_directory: str,
    tasks: List[Union[dict, TaskArgsType]] = None,
    runnable_tasks: Union[
        List[List[Union[dict, TaskArgsType]]],
        Mapping[str, List[Union[dict, TaskArgsType]]],
    ] = None,
) -> TaskFiles:
    """
    Assign task files to a multitask job, without writing anything. This is
    the pure half of `prepare_multitask_job`: it validates the inputs, sets
    `GBATCHKIT_ARGS_PATH` on each runnable (or on the job), and returns the
    files that still need to be written with `write_task_files`. No I/O is done.

    :param dict job: The job being prepared. It is modified in place.
    :param str working_directory: The directory where JSON tasks will be stored.
    :param tasks: Tasks, shared by all runnables. This is mutually exclusive
        with `runnable_tasks`.
    :type tasks: list[Union[dict, TaskArgsType]], optional
    :param runnable_tasks: Tasks per runnable. Either a list of task lists
        matched to runnables by position (files are named
        `runnable_{i}_tasks.json`), or a mapping of runnable `displayName` to
        task list (files are named `{name}_tasks.json`). When using a mapping,
        every runnable in the job must have a unique `displayName`, and keys
        are matched by `displayName` regardless of dict order. Names may only
        contain `[A-Za-z0-9_.-]`, cannot consist only of `.`, and must be
        unique. This is mutually exclusive with `tasks`.
    :type runnable_tasks: Union[list[list], dict[str, list]], optional
    :return: A list of `(path, tasks)` pairs to write.
    :rtype: list[tuple[str, list]]
    :raises ValueError: If both `tasks` and `runnable_tasks` are specified, if the number
        of `runnable_tasks` does not match the number of runnables in the job, if the
        number of tasks in any `runnable_tasks` does not match the required task count,
        if `runnable_tasks` is a mapping and runnables lack unique `displayName`s or
        keys do not match them, if a name is not a safe file name or is duplicated, or
        if no tasks or runnable tasks are provided.
    :raises ValueError: If there are no runnables provided in the job definition.
    """
    if tasks is not None and runnable_tasks is not None:
        raise ValueError("Specify tasks or runnable_tasks, not both")

    if not isinstance(working_directory, str) or not working_directory.strip():
        raise ValueError("working_directory must be a non-empty string")
    base_dir = working_directory.rstrip("/")
    if not base_dir:
        raise ValueError("working_directory must not be just '/'")

    runnables = job["taskGroups"][0]["taskSpec"].setdefault("runnables", [])
    if not runnables:
        raise ValueError("No runnables found in the job definition")

    num_runnables = len(runnables)
    num_tasks = job["taskGroups"][0]["taskCount"]

    if runnable_tasks is not None:
        if isinstance(runnable_tasks, Mapping):
            names = list(runnable_tasks.keys())
            for name in names:
                _validate_task_file_name(name, label="task file name")
            if len(set(names)) != len(names):
                raise ValueError("Task file names must be unique")

            runnable_names = [r.get("displayName") for r in runnables]
            if any(not n or not isinstance(n, str) for n in runnable_names):
                raise ValueError(
                    "Every runnable must have a displayName when runnable_tasks is a mapping "
                    "(or pass a list of task lists for positional matching)"
                )
            for r_name in runnable_names:
                _validate_task_file_name(r_name, label="runnable displayName")
            if len(set(runnable_names)) != len(runnable_names):
                raise ValueError("Runnable displayName values must be unique")

            if set(names) != set(runnable_names):
                missing = [n for n in runnable_names if n not in runnable_tasks]
                extra = [n for n in names if n not in set(runnable_names)]
                raise ValueError(
                    f"runnable_tasks keys must match runnable displayNames "
                    f"(missing={missing}, unexpected={extra})"
                )

            task_lists = [runnable_tasks[r_name] for r_name in runnable_names]
            filenames = [f"{r_name}_tasks.json" for r_name in runnable_names]
            task_names = runnable_names
        else:
            task_lists = list(runnable_tasks)
            if len(task_lists) != num_runnables:
                raise ValueError(
                    f"Need tasks for each of {num_runnables} runnables, got {len(task_lists)}"
                )
            filenames = [f"runnable_{i}_tasks.json" for i in range(len(task_lists))]
            task_names = None

        for i, runnable_task_list in enumerate(task_lists):
            if len(runnable_task_list) != num_tasks:
                label = f" ({task_names[i]!r})" if task_names else ""
                raise ValueError(
                    f"Need {num_tasks} tasks for runnable {i}{label}, got {len(runnable_task_list)}"
                )

        task_files = []
        for runnable, filename, runnable_task_list in zip(
            runnables, filenames, task_lists
        ):
            path = f"{base_dir}/{filename}"
            set_runnable_environment_variable(runnable, "GBATCHKIT_ARGS_PATH", path)
            task_files.append((path, runnable_task_list))
        return task_files

    if tasks is not None:
        if len(tasks) != num_tasks:
            raise ValueError(f"Need {num_tasks} tasks, got {len(tasks)}")

        path = f"{base_dir}/tasks.json"
        set_job_environment_variable(job, "GBATCHKIT_ARGS_PATH", path)
        return [(path, tasks)]

    raise ValueError("Need to specify either tasks or runnable_tasks")


def write_task_files(
    task_files: TaskFiles,
    credentials: Optional[Union[google.auth.credentials.Credentials, dict]] = None,
    project: Optional[str] = None,
) -> None:
    """
    Write the task files returned by `assign_task_files`, using `write_tasks`.

    :param task_files: `(path, tasks)` pairs, as returned by `assign_task_files`.
    :param credentials: Credentials object or parsed JSON dict for Google Auth.
    :param str project: GCP project ID.
    :return: None
    """
    for path, file_tasks in task_files:
        write_tasks(file_tasks, path, credentials=credentials, project=project)


def prepare_multitask_job(
    job: dict,
    working_directory: str,
    tasks: List[Union[dict, TaskArgsType]] = None,
    runnable_tasks: Union[
        List[List[Union[dict, TaskArgsType]]],
        Mapping[str, List[Union[dict, TaskArgsType]]],
    ] = None,
    credentials: Optional[Union[google.auth.credentials.Credentials, dict]] = None,
    project: Optional[str] = None,
):
    """
    Prepare a multitask job by assigning tasks, or per-runnable tasks to the job,
    configuring the necessary environment variables, and serializing the tasks
    to JSON files. Equivalent to `assign_task_files` followed by `write_task_files`;
    use those directly to keep the job build free of I/O.

    :param dict job: The job being prepared.
    :param str working_directory: The directory where JSON tasks will be stored.
    :param tasks: Tasks, shared by all runnables. This is mutually exclusive
        with `runnable_tasks`.
    :type tasks: list[Union[dict, TaskArgsType]], optional
    :param runnable_tasks: A list of tasks per runnable, or a mapping of runnable
        `displayName` to tasks per runnable (files are then named
        `{name}_tasks.json`). Must have a task list for each runnable. This is
        mutually exclusive with `tasks`.
    :type runnable_tasks: Union[list[list], dict[str, list]], optional
    :param credentials: Credentials object or parsed JSON dict for Google Auth.
    :param str project: GCP project ID.
    :return: None
    :raises ValueError: See `assign_task_files`.
    """
    task_files = assign_task_files(
        job, working_directory, tasks=tasks, runnable_tasks=runnable_tasks
    )
    write_task_files(task_files, credentials=credentials, project=project)


def write_tasks(
    tasks: List[Union[dict, TaskArgsType]],
    tasks_path: str,
    credentials: Optional[Union[google.auth.credentials.Credentials, dict]] = None,
    project: Optional[str] = None,
):
    """
    Write tasks to a JSON file.
    """
    open_kwargs = {}
    if credentials is not None or project is not None:
        creds, resolved_project = _resolve_credentials(
            credentials=credentials, project=project
        )
        gcs_client = storage.Client(credentials=creds, project=resolved_project)
        open_kwargs["transport_params"] = {"client": gcs_client}

    with smart_open.open(tasks_path, "w", **open_kwargs) as f:
        # str then write separated for ease of testing :-/
        json_str = json.dumps(
            [
                task.model_dump() if hasattr(task, "model_dump") else task
                for task in tasks
            ]
        )
        f.write(json_str)


def create_standard_job(
    region: str,
    compute_config: ComputeConfig,
    task_count: int,
    runnables: Union[List[Runnable], Mapping[str, Runnable]],
    parallelism: int = 1,
    task_count_per_node: int = 1,
    tmp_dir: str = None,
    tmp_dir_size_gb: int = None,
    network_interface: NetworkInterfaceConfig = None,
    service_account: ServiceAccountConfig = None,
    depends_on_job_ids: Optional[JobDependencies] = None,
) -> dict:
    job = create_job_base(
        task_count, task_count_per_node=task_count_per_node, parallelism=parallelism
    )
    if isinstance(runnables, Mapping):
        for name, runnable in runnables.items():
            if runnable.display_name and runnable.display_name != name:
                raise ValueError(
                    f"Runnable display_name {runnable.display_name!r} does not match key {name!r}"
                )
            add_runnable(job, runnable.model_copy(update={"display_name": name}))
    else:
        for runnable in runnables:
            add_runnable(job, runnable)

    apply_allocation_policy(job, region, compute_config)
    apply_cloud_log_policy(job)

    if tmp_dir is not None:
        if tmp_dir_size_gb is None:
            raise ValueError("tmp_dir_size_gb must be set when tmp_dir is provided")
        add_tmp_dir(job, tmp_dir, tmp_dir_size_gb)
    elif tmp_dir_size_gb is not None:
        raise ValueError("tmp_dir_size_gb cannot be set without tmp_dir")

    if network_interface:
        add_networking_interface(job, network_interface)

    if service_account:
        add_service_account(job, service_account)

    if depends_on_job_ids:
        add_job_dependencies(job, depends_on_job_ids)

    return job


def create_job_base(
    task_count: int,
    task_count_per_node: int,
    parallelism: int,
    preemption_retry_count: int = 3,
) -> dict:
    parallelism = parallelism or 1
    return {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [],
                    "maxRetryCount": preemption_retry_count,
                    "lifecyclePolicies": [
                        {
                            "action": "RETRY_TASK",
                            "actionCondition": {"exitCodes": [50001]},
                        }
                    ],
                },
                "taskCount": task_count,
                "taskCountPerNode": task_count_per_node,
                "parallelism": parallelism,
            }
        ]
    }


def add_runnable(job: dict, runnable: Runnable) -> None:
    """
    Add a runnable to the job definition.
    """
    runnables = job["taskGroups"][0]["taskSpec"].setdefault("runnables", [])

    if isinstance(runnable, ContainerRunnable):
        entry: dict = {"container": runnable.model_dump(exclude={"display_name"})}
        if runnable.display_name:
            entry["displayName"] = runnable.display_name
        runnables.append(entry)
    else:
        raise TypeError("Unsupported runnable type: {}".format(type(runnable)))


def apply_allocation_policy(
    job: dict,
    region: str,
    compute_config: ComputeConfig,
) -> None:
    """
    Apply an allocation policy to the job definition: machine type (or compute resources),
    provisioning model, and GPU.
    """
    if (compute_config.accelerator_type and not compute_config.accelerator_count) or (
        compute_config.accelerator_count and not compute_config.accelerator_type
    ):
        raise ValueError("GPU type and GPU count must be set together")
    if compute_config.provisioning_model not in ["SPOT", "STANDARD"]:
        raise ValueError("Provisioning model must be either SPOT or STANDARD")

    policy: dict = {
        "provisioningModel": compute_config.provisioning_model,
    }
    if compute_config.machine_type:
        policy["machineType"] = compute_config.machine_type

    job["allocationPolicy"] = {
        "instances": [
            {
                "policy": policy,
            }
        ],
        "location": {"allowedLocations": [f"regions/{region}"]},
    }

    if compute_config.accelerator_type:
        job["allocationPolicy"]["instances"][0]["installGpuDrivers"] = True
        policy["accelerators"] = [
            {
                "type": compute_config.accelerator_type,
                "count": compute_config.accelerator_count,
            }
        ]

    if compute_config.cpus is not None and compute_config.memory_gb is not None:
        cpu_milli = round(compute_config.cpus * 1000)
        memory_mib = round(compute_config.memory_gb * 1024)
        if cpu_milli < 1:
            raise ValueError(
                f"cpus must resolve to at least 1 milliCPU, got {compute_config.cpus!r}"
            )
        if memory_mib < 1:
            raise ValueError(
                f"memory_gb must resolve to at least 1 MiB, got {compute_config.memory_gb!r}"
            )
        task_groups = job.setdefault("taskGroups", [{"taskSpec": {}}])
        task_spec = task_groups[0].setdefault("taskSpec", {})
        task_spec["computeResource"] = {
            "cpuMilli": cpu_milli,
            "memoryMib": memory_mib,
        }
    elif "taskGroups" in job and job["taskGroups"]:
        task_spec = job["taskGroups"][0].get("taskSpec")
        if isinstance(task_spec, dict):
            task_spec.pop("computeResource", None)


def apply_cloud_log_policy(job: dict) -> None:
    """
    Apply a cloud logging policy to the job definition.
    """
    job["logsPolicy"] = {
        "destination": "CLOUD_LOGGING",
    }


def _validate_disk_size_gb(size_gb: Union[int, float]) -> None:
    if (
        isinstance(size_gb, bool)
        or not isinstance(size_gb, (int, float))
        or not math.isfinite(size_gb)
        or size_gb <= 0
    ):
        raise ValueError(f"size_gb must be a positive number, got {size_gb!r}")


def add_tmp_dir(
    job: dict,
    tmp_dir: str,
    tmp_dir_size_gb: int,
) -> None:
    """
    Add a temporary directory to the job definition.
    """
    if not tmp_dir or not isinstance(tmp_dir, str):
        raise ValueError(
            "tmp_dir must be located in /mnt/disks/ and consist of a single name (e.g., /mnt/disks/workspace)."
        )
    # Validation for attached disks being mounted as volumes located in /mnt/disks/
    # Raises ValueError if tmp_dir is outside /mnt/disks or is not a single name (no subdirectories).
    normalized_path = posixpath.normpath(tmp_dir)
    parts = PurePosixPath(normalized_path).parts

    if len(parts) != 4 or parts[0] != "/" or parts[1] != "mnt" or parts[2] != "disks":
        raise ValueError(
            "tmp_dir must be located in /mnt/disks/ and consist of a single name (e.g., /mnt/disks/workspace)."
        )

    _validate_disk_size_gb(tmp_dir_size_gb)

    volume_name = "job-workspace"
    add_attached_disk(job, volume_name, tmp_dir_size_gb)
    add_job_storage_volume(job, tmp_dir, volume_name)
    set_job_environment_variable(job, "TMPDIR", tmp_dir)


def add_attached_disk(
    job: dict,
    device_name: str,
    size_gb: int,
    disk_type: str = "pd-balanced",
) -> None:
    """
    Set the boot disk size for the job definition.
    """
    _validate_disk_size_gb(size_gb)
    disks = job["allocationPolicy"]["instances"][0]["policy"].setdefault("disks", [])

    size_gb = math.ceil(size_gb)

    disks.append(
        {
            "deviceName": device_name,
            "newDisk": {
                "type": disk_type,
                "sizeGb": size_gb,
            },
        }
    )


def add_job_storage_volume(job: dict, tmp_dir: str, volume_name: str):
    """
    Add a volume to the job definition.
    """
    volumes = job["taskGroups"][0]["taskSpec"].setdefault("volumes", [])
    volumes.append(
        {
            "mountPath": tmp_dir,
            "deviceName": volume_name,
        }
    )
    pass


def set_job_environment_variable(
    job: dict,
    key: str,
    value: str,
) -> None:
    """
    Set an environment variable for the task in the job definition.
    """
    env = job["taskGroups"][0]["taskSpec"].setdefault("environment", {})
    env_vars = env.setdefault("variables", {})
    env_vars[key] = value


def set_runnable_environment_variable(
    runnable: dict,
    key: str,
    value: str,
) -> None:
    """
    Set an environment variable for the runnable in the job definition.
    """
    env = runnable.setdefault("environment", {})
    env_vars = env.setdefault("variables", {})
    env_vars[key] = value


def add_networking_interface(job: dict, networking_interface: NetworkInterfaceConfig):
    network_interfaces = (
        job["allocationPolicy"]
        .setdefault("network", {})
        .setdefault("networkInterfaces", [])
    )
    network_interfaces.append(networking_interface.model_dump())


def add_service_account(job: dict, service_account: ServiceAccountConfig):
    job["allocationPolicy"]["serviceAccount"] = service_account.model_dump()


def add_job_dependencies(
    job: dict,
    job_ids: JobDependencies,
    type: Union[DependencyType, str] = DependencyType.SUCCEEDED,
) -> None:
    """Add job dependencies to the job definition.

    ``job_ids`` is either a list of job IDs, each depending on ``type``
    (succeeded, by default), or a map of job ID to its own dependency type.
    """
    if isinstance(job_ids, Mapping):
        items = dict(job_ids)
    else:
        items = dict.fromkeys(job_ids, type)

    # DependencyType(...) checks plain strings too, so "FAILD" fails here, at build time.
    items = {job_id: DependencyType(t).value for job_id, t in items.items() if job_id}
    if not items:
        return

    dependencies = job.setdefault("dependencies", [{"items": {}}])[0]
    dependencies["items"].update(items)

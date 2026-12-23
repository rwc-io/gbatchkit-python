# gbatchkit-python

A lightweight Python toolkit for running jobs on **Google Cloud Batch** without wrestling with verbose API boilerplate.

Google Cloud Batch lets you run containerized scripts in the cloud without managing VMs yourself. `gbatchkit` gives you clean helpers to:

- **Define and submit jobs** (compute, GPUs, temp disks, networking, service accounts, and job dependencies).
- **Run multi-task jobs** by passing per-task arguments through Google Cloud Storage (GCS) and reading them cleanly inside your container.

---

## Installation

Requires Python 3.10–3.15.

```bash
pip install gbatchkit
```

You'll also need a Google Cloud project with the Batch API enabled and local credentials configured (for example, via `gcloud auth application-default login`—see [Authentication](#authentication--in-memory-credentials) for other options).

---

## Getting Started

Here is a minimal example that runs `my-script.py` inside a Docker container on Google Cloud Batch:

```python
from gbatchkit.jobs import create_standard_job, submit_job
from gbatchkit.types import ComputeConfig, ContainerRunnable

region = "us-central1"
compute_config = ComputeConfig(
    machine_type="n1-standard-4",
    provisioning_model="SPOT",  # or "STANDARD"
)

runnable = ContainerRunnable(
    image_uri="gcr.io/my-project/my-image:latest",
    entrypoint="python",
    commands=["my-script.py"],
)

job = create_standard_job(
    region=region,
    compute_config=compute_config,
    task_count=1,
    runnables=[runnable],
)

submit_job(job, job_id="my-unique-job-id", region=region)
```

> **Tip:** You can also let Google Cloud Batch choose a machine type automatically by specifying CPUs and memory instead of `machine_type`:
> `ComputeConfig(cpus=4, memory_gb=16, provisioning_model="SPOT")`.
> Or build any `ComputeConfig` from a short string using `parse_compute_config("n1-standard-4:SPOT")`, `parse_compute_config("4cpu,16gb:SPOT")`, or with a GPU like `parse_compute_config("n1-standard-4:STANDARD+nvidia-tesla-t4:1")` / `parse_compute_config("4cpu,16gb:SPOT+nvidia-tesla-t4:1")`.

---

## Running Multi-Task Jobs

Often you want to run the same container across many different inputs (for example, processing 100 files in parallel). Instead of creating 100 separate jobs, you can submit **one** job with `task_count` tasks and let `gbatchkit` pass each task its own arguments via Google Cloud Storage.

### 1. Submit the job with task arguments

`prepare_multitask_job` writes your list of task arguments to a JSON file in GCS and sets the `GBATCHKIT_ARGS_PATH` environment variable on the job:

```python
from gbatchkit.jobs import create_standard_job, prepare_multitask_job, submit_job
from gbatchkit.types import ComputeConfig, ContainerRunnable

region = "us-central1"
compute_config = ComputeConfig(machine_type="n1-standard-4")
runnable = ContainerRunnable(
    image_uri="gcr.io/my-project/my-image:latest",
    entrypoint="python",
    commands=["my-script.py"],
)

task_arguments = [
    {"a": 1, "b": 2},
    {"a": 3, "b": 4},
]

job = create_standard_job(
    region=region,
    compute_config=compute_config,
    task_count=len(task_arguments),
    runnables=[runnable],
    parallelism=2,  # run up to 2 tasks concurrently
)

working_directory = "gs://my-bucket/jobs/my-unique-job-id"
prepare_multitask_job(job, working_directory, tasks=task_arguments)

submit_job(job, job_id="my-unique-job-id", region=region)
```

### 2. Read the arguments inside your script

Inside `my-script.py`, call `get_task_arguments()`. When running on Batch, it reads `GBATCHKIT_ARGS_PATH` and automatically picks out the entry for the current task (`BATCH_TASK_INDEX`):

```python
from pydantic import BaseModel
from gbatchkit.inputs import get_task_arguments

class MyArgs(BaseModel):
    a: int
    b: int

# Returns a MyArgs instance
args = get_task_arguments(task_args_cls=MyArgs)
print(args.a, args.b)
```

If you omit `task_args_cls`, `get_task_arguments()` returns a plain `dict`.

**Local testing bonus:** When `GBATCHKIT_ARGS_PATH` is not set, `get_task_arguments(task_args_cls=MyArgs)` falls back to parsing command-line flags, so you can test the same script locally with:

```bash
python my-script.py --a 1 --b 2
```

### Multiple runnables in a job

A Batch job can run multiple containers in sequence for each task. You can pass a dict of named runnables to `create_standard_job` and give each runnable its own task arguments with `runnable_tasks`:

```python
preprocess_runnable = ContainerRunnable(
    image_uri="gcr.io/my-project/my-image:latest",
    entrypoint="python",
    commands=["preprocess.py"],
)
predict_runnable = ContainerRunnable(
    image_uri="gcr.io/my-project/my-image:latest",
    entrypoint="python",
    commands=["predict.py"],
)

preprocess_tasks = [{"input": "file1.csv"}, {"input": "file2.csv"}]
predict_tasks = [{"model": "v1"}, {"model": "v2"}]

job = create_standard_job(
    region=region,
    compute_config=compute_config,
    task_count=2,
    runnables={"preprocess": preprocess_runnable, "predict": predict_runnable},
)

prepare_multitask_job(
    job,
    working_directory="gs://my-bucket/jobs/pipeline-1",
    runnable_tasks={"preprocess": preprocess_tasks, "predict": predict_tasks},
)

submit_job(job, job_id="pipeline-1", region=region)
```

> **Note:** Batch requires every runnable in a job to have the same number of tasks (`task_count`). If you pass `runnable_tasks` as a mapping, every runnable must have a unique name (via the dict passed to `create_standard_job` or `ContainerRunnable(..., display_name=...)`). Names may only contain `[A-Za-z0-9_.-]` and cannot consist only of `.`.

---

## Job Configuration Options

`create_standard_job` accepts several optional parameters for common infrastructure needs:

- **Concurrency (`parallelism`, `task_count_per_node`)**: Control how many tasks run at once and how many tasks share each VM.
- **Temporary disk (`tmp_dir`, `tmp_dir_size_gb`)**: Attach a persistent disk for scratch files and automatically set `TMPDIR`. `tmp_dir` must be a single directory under `/mnt/disks/` (for example, `tmp_dir="/mnt/disks/workspace"`, `tmp_dir_size_gb=50`).
- **Networking (`network_interface`)**: Pass a `NetworkInterfaceConfig(network=..., subnetwork=..., no_external_ip_address=...)` from `gbatchkit.types`.
- **Service account (`service_account`)**: Pass a `ServiceAccountConfig(email=..., scopes=...)` from `gbatchkit.types` to control what permissions the VM has.
- **Job dependencies (`depends_on_job_ids`)**: Wait for other Batch jobs before starting (GCP Batch public preview feature). Pass a list of job IDs (all must succeed) or a dict mapping job IDs to `"SUCCEEDED"`, `"FAILED"`, or `"FINISHED"` (or `DependencyType` enum values).

---

## Separating Job Building from GCS Uploads

`prepare_multitask_job` mutates the job definition *and* uploads task JSON files to GCS. If you want to build and validate your job definition first without performing any cloud I/O, split it into `assign_task_files` and `write_task_files`:

```python
from gbatchkit.jobs import assign_task_files, submit_job, write_task_files

# Pure in-memory step: validates inputs, sets GBATCHKIT_ARGS_PATH, writes nothing
task_files = assign_task_files(
    job,
    "gs://my-bucket/jobs/pipeline-1",
    runnable_tasks={"preprocess": preprocess_tasks, "predict": predict_tasks},
)

# Later, when ready to run:
write_task_files(task_files)
submit_job(job, job_id="pipeline-1", region=region)
```

`prepare_multitask_job` is simply `assign_task_files` followed by `write_task_files`.

---

## Authentication & In-Memory Credentials

By default, `gbatchkit` uses Google Cloud's **Application Default Credentials (ADC)**.

In environments where credentials are held in memory (such as a web server handling per-session credentials), you can pass an explicit `credentials` argument—either a `google.auth.credentials.Credentials` object or a parsed service account JSON `dict`—along with an optional `project` to `submit_job`, `prepare_multitask_job`, `write_task_files`, `write_tasks`, and `get_task_arguments`:

```python
credentials_json = {
    "type": "service_account",
    "project_id": "my-project",
    "private_key_id": "...",
    "private_key": "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n",
    "client_email": "service-account@my-project.iam.gserviceaccount.com",
    "client_id": "...",
    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    "token_uri": "https://oauth2.googleapis.com/token",
}

prepare_multitask_job(
    job,
    working_directory="gs://my-bucket/jobs",
    tasks=task_arguments,
    credentials=credentials_json,
)

submit_job(
    job,
    job_id="my-unique-job-id",
    region=region,
    credentials=credentials_json,
)
```

---

## Where to Learn More

- **Job creation & submission**: [`src/gbatchkit/jobs.py`](https://github.com/rwc-io/gbatchkit-python/blob/main/src/gbatchkit/jobs.py)
- **Configuration types & `parse_compute_config`**: [`src/gbatchkit/types.py`](https://github.com/rwc-io/gbatchkit-python/blob/main/src/gbatchkit/types.py)
- **Reading task arguments**: [`src/gbatchkit/inputs.py`](https://github.com/rwc-io/gbatchkit-python/blob/main/src/gbatchkit/inputs.py)
- **Runnable task script example**: [`tests/example_task.py`](https://github.com/rwc-io/gbatchkit-python/blob/main/tests/example_task.py)
- **Unit tests**: [`tests/gbatchkit/`](https://github.com/rwc-io/gbatchkit-python/tree/main/tests/gbatchkit)


# gbatchkit-python
Google Cloud Platform Batch Kit (GBK)

## Why GBatchKit?

GCP Batch is a powerful serverless computing platform. `gbatchkit` provides lightweight tools to use Batch more effectively.

Key features:

* Create a straightforward job easily. This will run `my-script.py` in the given container on Batch.

  ```python
  container_uri = "container_uri"
  runnable = ContainerRunnable(
    image_uri=container_uri,
    entrypoint="python",
    commands=["my-script.py"]
  )
  task_count = 1
  job = create_standard_job(region, compute_config, task_count, [runnable])
  submit_job(job, "my_unique_job_id", region)
  ```

  * Also supports:
    * Customize the `service_account` and `network_interface` used to run the job.
    * Allocate a persistent disk for temp files.
    * Add dependency to other jobs (GCP Batch public preview feature).

* Create multi-task jobs (for one or multiple runnables).

  * Uses Google Cloud Storage to store task arguments.

  ```python
  task_arguments = [{"a": 1, "b": 2}, {"a": 3, "b": 4}]
  job = create_standard_job(region, compute_config, len(task_arguments), runnable)
  working_directory = "gs://a-bucket/a-directory/jobs"
  prepare_multitask_job(job, working_directory, tasks=task_arguments)
  submit_job(job, "my_unique_job_id", region)
  ```

  * Supports different arguments per runnable. In this example, the 1st runnable python script takes arguments `a` and `b` and the second runnable python script takes arguments `c` and `d`. Note that Batch requires all runnables to have the same number of tasks.

    ```python
    container_uri = "container_uri"
    runnable1 = ContainerRunnable(
      image_uri=container_uri,
      entrypoint="python",
      commands=["script1.py"]
    )
    runnable2 = ContainerRunnable(
      image_uri=container_uri,
      entrypoint="python",
      commands=["script2.py"]
    )
    task_arguments = [
      [{"a": 1, "b": 2}, {"a": 3, "b": 4}],
      [{"c": 1, "d": 2}, {"c": 3, "d": 4}],
    ]
    
    job = create_standard_job(region, compute_config, task_count=2, runnables=[runnable1, runnable2])
    working_directory = "gs://a-bucket/a-directory/jobs"
    prepare_multitask_job(job, working_directory, tasks=task_arguments)
    
    submit_job(job, "my_unique_job_id", region)
    ```

## Build the job first, upload task files at submit time

`prepare_multitask_job` sets the environment variables on the job *and* writes the task files. To keep building the job free of I/O, use the two halves separately:

```python
# Give runnables names (via display_name on ContainerRunnable, or a dict passed to create_standard_job):
job = create_standard_job(
    region,
    compute_config,
    task_count=len(preprocess_tasks),
    runnables={"preprocess": preprocess_runnable, "predict": predict_runnable},
)

# Pure: validates, sets GBATCHKIT_ARGS_PATH, returns [(path, tasks), ...]. Writes nothing.
task_files = assign_task_files(
    job,
    "gs://a-bucket/a-directory/jobs",
    # Mapping keys match each runnable's displayName (key order does not matter) and give
    # files like preprocess_tasks.json, predict_tasks.json.
    # A plain list of lists matches by position and gives runnable_0_tasks.json, runnable_1_tasks.json, ...
    runnable_tasks={"preprocess": preprocess_tasks, "predict": predict_tasks},
)

# Later, just before submitting:
write_task_files(task_files)
submit_job(job, "my_unique_job_id", region)
```

When `runnable_tasks` is a mapping, every runnable in `job` must have a unique `displayName` (set via `ContainerRunnable(..., display_name=...)` or by passing a dict of runnables to `create_standard_job`), and the mapping's keys must match those `displayName`s. Names may contain only `[A-Za-z0-9_.-]` (cannot consist only of `.`) and must be unique. `prepare_multitask_job` is `assign_task_files` followed by `write_task_files`.

## Authentication & In-Memory Credentials

By default, functions in `gbatchkit` fall back to Application Default Credentials (ADC).

For environments where credentials are held in memory (such as web servers handling per-session credentials), you can pass an explicit `credentials` argument to `submit_job`, `prepare_multitask_job`, `write_task_files`, `write_tasks`, or `get_task_arguments`.

The `credentials` parameter accepts either a `google.auth.credentials.Credentials` object or a raw parsed JSON dictionary (e.g. from a service account key file).

```python
# In-memory service account credentials JSON dict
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

# The credential drives both GCP Batch job submission and GCS task-file I/O
prepare_multitask_job(
    job,
    working_directory="gs://a-bucket/jobs",
    tasks=task_arguments,
    credentials=credentials_json,
)

submit_job(
    job,
    job_id="my_unique_job_id",
    region=region,
    credentials=credentials_json,
)
```

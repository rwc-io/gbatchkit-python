import json
from unittest.mock import MagicMock, patch

import google.api_core.exceptions
import google.auth
import pytest
from google.cloud import batch_v1, batch_v1alpha
from google.protobuf.json_format import ParseError

from gbatchkit.jobs import (
    add_attached_disk,
    add_job_dependencies,
    add_tmp_dir,
    create_standard_job,
    prepare_multitask_job,
    submit_job,
)
from gbatchkit.types import (
    ComputeConfig,
    ContainerRunnable,
    DependencyType,
    NetworkInterfaceConfig,
    ServiceAccountConfig,
)


@patch("google.cloud.batch_v1.BatchServiceClient")
def test_submit_job_v1(mock_client_cls):
    mock_client = MagicMock()
    mock_client_cls.return_value = mock_client
    expected_created_job = MagicMock()
    mock_client.create_job.return_value = expected_created_job

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    result = submit_job(
        job, job_id="test-job-id", region="us-central1", project="my-test-project"
    )

    assert result == expected_created_job
    mock_client.create_job.assert_called_once()
    _, kwargs = mock_client.create_job.call_args
    request = kwargs["request"]
    assert request.parent == "projects/my-test-project/locations/us-central1"
    assert request.job_id == "test-job-id"
    assert isinstance(request.job, batch_v1.Job)


@patch("google.cloud.batch_v1alpha.BatchServiceClient")
def test_submit_job_v1alpha_with_dependencies(mock_client_cls):
    mock_client = MagicMock()
    mock_client_cls.return_value = mock_client
    expected_created_job = MagicMock()
    mock_client.create_job.return_value = expected_created_job

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ],
        "dependencies": [
            {
                "items": {
                    "job-id-1": "SUCCEEDED",
                }
            }
        ],
    }

    result = submit_job(
        job, job_id="test-job-id", region="us-central1", project="my-test-project"
    )

    assert result == expected_created_job
    mock_client.create_job.assert_called_once()
    _, kwargs = mock_client.create_job.call_args
    request = kwargs["request"]
    assert request.parent == "projects/my-test-project/locations/us-central1"
    assert request.job_id == "test-job-id"
    assert isinstance(request.job, batch_v1alpha.Job)


@patch("google.cloud.batch_v1.BatchServiceClient")
@patch("google.auth.default")
def test_submit_job_project_fallback(mock_auth_default, mock_client_cls):
    mock_client = MagicMock()
    mock_client_cls.return_value = mock_client
    mock_auth_default.return_value = (MagicMock(), "adc-project")

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    submit_job(job, job_id="test-job-id", region="us-central1")

    mock_auth_default.assert_called_once()
    _, kwargs = mock_client.create_job.call_args
    request = kwargs["request"]
    assert request.parent == "projects/adc-project/locations/us-central1"


@patch("google.auth.default")
def test_submit_job_missing_project_raises_error(mock_auth_default):
    mock_auth_default.side_effect = google.auth.exceptions.DefaultCredentialsError()

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    with pytest.raises(
        ValueError,
        match="Could not determine project",
    ):
        submit_job(job, job_id="test-job-id", region="us-central1")


def test_submit_job_validation():
    valid_job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    # Empty job
    with pytest.raises(ValueError, match="Job definition is empty"):
        submit_job({}, job_id="test-job", region="us-central1", project="proj")

    # Empty job_id
    with pytest.raises(ValueError, match="Job ID must be 1-63 characters"):
        submit_job(valid_job, job_id="", region="us-central1", project="proj")

    # Job ID too long (64 chars)
    with pytest.raises(ValueError, match="Job ID must be 1-63 characters"):
        submit_job(valid_job, job_id="a" * 64, region="us-central1", project="proj")

    # Empty region
    with pytest.raises(ValueError, match="Region is required"):
        submit_job(valid_job, job_id="test-job", region="", project="proj")


@patch("google.cloud.batch_v1.BatchServiceClient")
def test_submit_job_63_char_job_id_allowed(mock_client_cls):
    mock_client = MagicMock()
    mock_client_cls.return_value = mock_client

    valid_job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    submit_job(valid_job, job_id="a" * 63, region="us-central1", project="proj")
    mock_client.create_job.assert_called_once()


@patch("google.cloud.batch_v1.BatchServiceClient")
def test_submit_job_strict_unknown_fields_error(mock_client_cls):
    job_with_unknown_field = {
        "invalidUnknownField": "value",
        "taskGroups": [],
    }

    with pytest.raises(ParseError):
        submit_job(
            job_with_unknown_field,
            job_id="test-job",
            region="us-central1",
            project="proj",
        )


@patch("google.cloud.batch_v1.BatchServiceClient")
def test_submit_job_api_error_propagation(mock_client_cls):
    mock_client = MagicMock()
    mock_client_cls.return_value = mock_client
    mock_client.create_job.side_effect = google.api_core.exceptions.PermissionDenied(
        "Permission denied"
    )

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    with pytest.raises(google.api_core.exceptions.PermissionDenied):
        submit_job(job, job_id="test-job-id", region="us-central1", project="proj")


@patch("smart_open.open", new_callable=pytest.MonkeyPatch)
def test_prepare_multitask_job_with_single_task_list(monkeypatch):
    mock_open_func = MagicMock()
    monkeypatch.setattr("smart_open.open", mock_open_func)

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "image_uri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 3,
            }
        ]
    }

    tasks = [
        {"task_id": 1, "param": "value1"},
        {"task_id": 2, "param": "value2"},
        {"task_id": 3, "param": "value3"},
    ]

    prepare_multitask_job(job=job, tasks=tasks, working_directory="/test-dir")

    mock_open_func.assert_called_once_with("/test-dir/tasks.json", "w")
    handle = mock_open_func.return_value.__enter__.return_value
    handle.write.assert_called_once_with(
        '[{"task_id": 1, "param": "value1"}, {"task_id": 2, "param": "value2"}, {"task_id": 3, "param": "value3"}]'
    )
    assert (
        job["taskGroups"][0]["taskSpec"]["environment"]["variables"][
            "GBATCHKIT_ARGS_PATH"
        ]
        == "/test-dir/tasks.json"
    )


def test_prepare_multitask_job_with_tasks_per_runnable():
    mock_files = {}

    def fake_smart_open(path, mode="r"):
        class FakeFile:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_val, exc_tb):
                pass

            def write(self, content):
                mock_files[path] = content

        return FakeFile()

    job = {
        "taskGroups": [
            {
                "taskCount": 2,
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "image_uri": "test-image-1",
                                "entrypoint": "test-command-1",
                            }
                        },
                        {
                            "container": {
                                "image_uri": "test-image-2",
                                "entrypoint": "test-command-2",
                            }
                        },
                    ]
                },
            }
        ]
    }

    runnable_tasks = [
        [{"task1_id": "runnable1_task1"}, {"task1_id": "runnable1_task2"}],
        [{"task2_id": "runnable2_task1"}, {"task2_id": "runnable2_task2"}],
    ]

    with patch("smart_open.open", side_effect=fake_smart_open):
        prepare_multitask_job(
            job=job, runnable_tasks=runnable_tasks, working_directory="/test-dir"
        )

    assert mock_files["/test-dir/runnable_0_tasks.json"] == (
        '[{"task1_id": "runnable1_task1"}, {"task1_id": "runnable1_task2"}]'
    )
    assert mock_files["/test-dir/runnable_1_tasks.json"] == (
        '[{"task2_id": "runnable2_task1"}, {"task2_id": "runnable2_task2"}]'
    )

    # Verify environment variables
    assert (
        job["taskGroups"][0]["taskSpec"]["runnables"][0]["environment"]["variables"][
            "GBATCHKIT_ARGS_PATH"
        ]
        == "/test-dir/runnable_0_tasks.json"
    )
    assert (
        job["taskGroups"][0]["taskSpec"]["runnables"][1]["environment"]["variables"][
            "GBATCHKIT_ARGS_PATH"
        ]
        == "/test-dir/runnable_1_tasks.json"
    )


def test_create_standard_job():
    job = create_standard_job(
        region="a-region",
        compute_config=ComputeConfig(
            machine_type="n1-standard-123",
            accelerator_type="NVIDIA_TESLA_V100",
            accelerator_count=7,
        ),
        task_count=1,
        runnables=[
            ContainerRunnable(
                image_uri="gcr.io/my-project/my-image",
                entrypoint="command",
                commands=["arg1", "arg2"],
            ),
            ContainerRunnable(
                image_uri="gcr.io/my-project/my-image-2",
                entrypoint="command-2",
                commands=["arg1-2", "arg2-2"],
            ),
        ],
        tmp_dir="/mnt/disks/tmp-workspace",
        tmp_dir_size_gb=321,
        network_interface=NetworkInterfaceConfig(
            network="projects/my-project/global/networks/my-network",
            subnetwork="projects/my-project/regions/us-central1/subnetworks/my-subnetwork",
        ),
        service_account=ServiceAccountConfig(
            email="service@account.com",
            scopes=["scope1", "scope2"],
        ),
        depends_on_job_ids=["job-id-1", "job-id-2"],
    )

    assert job == {
        "taskGroups": [
            {
                "taskSpec": {
                    "maxRetryCount": 3,
                    "lifecyclePolicies": [
                        {
                            "action": "RETRY_TASK",
                            "actionCondition": {"exitCodes": [50001]},
                        }
                    ],
                    "environment": {
                        "variables": {"TMPDIR": "/mnt/disks/tmp-workspace"},
                    },
                    "runnables": [
                        {
                            "container": {
                                "image_uri": "gcr.io/my-project/my-image",
                                "entrypoint": "command",
                                "commands": ["arg1", "arg2"],
                            }
                        },
                        {
                            "container": {
                                "image_uri": "gcr.io/my-project/my-image-2",
                                "entrypoint": "command-2",
                                "commands": ["arg1-2", "arg2-2"],
                            }
                        },
                    ],
                    "volumes": [
                        {
                            "deviceName": "job-workspace",
                            "mountPath": "/mnt/disks/tmp-workspace",
                        }
                    ],
                },
                "taskCount": 1,
                "taskCountPerNode": 1,
                "parallelism": 1,
            }
        ],
        "allocationPolicy": {
            "instances": [
                {
                    "installGpuDrivers": True,
                    "policy": {
                        "machineType": "n1-standard-123",
                        "provisioningModel": "SPOT",
                        "accelerators": [
                            {
                                "type": "NVIDIA_TESLA_V100",
                                "count": 7,
                            }
                        ],
                        "disks": [
                            {
                                "deviceName": "job-workspace",
                                "newDisk": {
                                    "type": "pd-balanced",
                                    "sizeGb": 321,
                                },
                            }
                        ],
                    },
                }
            ],
            "location": {
                "allowedLocations": ["regions/a-region"],
            },
            "network": {
                "networkInterfaces": [
                    {
                        "network": "projects/my-project/global/networks/my-network",
                        "subnetwork": "projects/my-project/regions/us-central1/subnetworks/my-subnetwork",
                        "no_external_ip_address": False,
                    }
                ],
            },
            "serviceAccount": {
                "email": "service@account.com",
                "scopes": ["scope1", "scope2"],
            },
        },
        "logsPolicy": {"destination": "CLOUD_LOGGING"},
        "dependencies": [
            {
                "items": {
                    "job-id-1": "SUCCEEDED",
                    "job-id-2": "SUCCEEDED",
                }
            }
        ],
    }


def test_add_attached_disk():
    job = {
        "allocationPolicy": {
            "instances": [
                {
                    "policy": {
                        "disks": [],
                    }
                }
            ]
        }
    }

    add_attached_disk(job, "disk-1", 123.456)

    assert job["allocationPolicy"]["instances"][0]["policy"]["disks"] == [
        {
            "deviceName": "disk-1",
            "newDisk": {
                "type": "pd-balanced",
                "sizeGb": 124,
            },
        }
    ]


def test_add_dependency():
    job = {}

    add_job_dependencies(job, [])
    assert job == {}

    add_job_dependencies(job, ["job-id-1", "job-id-2"])
    assert job["dependencies"] == [
        {
            "items": {
                "job-id-1": "SUCCEEDED",
                "job-id-2": "SUCCEEDED",
            }
        }
    ]


def test_add_dependency_with_custom_type_and_mapping():
    job = {}

    # List with custom type parameter (string and enum)
    add_job_dependencies(job, ["job-failed-1"], type="FAILED")
    assert job["dependencies"][0]["items"]["job-failed-1"] == "FAILED"

    add_job_dependencies(job, ["job-finished-1"], type=DependencyType.FINISHED)
    assert job["dependencies"][0]["items"]["job-finished-1"] == "FINISHED"

    # Mapping of job_id -> dependency condition
    job2 = {}
    add_job_dependencies(
        job2,
        {
            "job-a": "SUCCEEDED",
            "job-b": DependencyType.FAILED,
            "job-c": "FINISHED",
            "": "SUCCEEDED",  # empty string job ID should be filtered out
        },
    )
    assert job2["dependencies"] == [
        {
            "items": {
                "job-a": "SUCCEEDED",
                "job-b": "FAILED",
                "job-c": "FINISHED",
            }
        }
    ]


def test_add_dependency_invalid_type_raises():
    job = {}
    with pytest.raises(ValueError):
        add_job_dependencies(job, ["job-1"], type="FAILD")

    with pytest.raises(ValueError):
        add_job_dependencies(job, {"job-1": "UNKNOWN_CONDITION"})


def test_create_standard_job_with_dependency_mapping():
    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(machine_type="n1-standard-1"),
        task_count=1,
        runnables=[
            ContainerRunnable(
                image_uri="gcr.io/my-project/my-image",
                entrypoint="command",
                commands=[],
            )
        ],
        depends_on_job_ids={"align": "SUCCEEDED", "qc": DependencyType.FINISHED},
    )

    assert job["dependencies"] == [
        {
            "items": {
                "align": "SUCCEEDED",
                "qc": "FINISHED",
            }
        }
    ]


def test_add_tmp_dir_validation_success():
    job = {
        "allocationPolicy": {"instances": [{"policy": {}}]},
        "taskGroups": [{"taskSpec": {}}],
    }
    add_tmp_dir(job, "/mnt/disks/workspace", 10)
    assert (
        job["taskGroups"][0]["taskSpec"]["volumes"][0]["mountPath"]
        == "/mnt/disks/workspace"
    )

    add_tmp_dir(job, "/mnt/disks/workspace/", 10)


@pytest.mark.parametrize(
    "invalid_tmp_dir",
    [
        "/mnt/disks",
        "/mnt/disks/",
        "/mnt/disks/workspace/sub",
        "/mnt/disks/workspace/sub/",
        "/other/mnt/disks/workspace",
        "mnt/disks/workspace",
        "/mnt/disks/..",
        "/mnt/disks/workspace/..",
        "/mnt/disks/workspace/../..",
    ],
)
def test_add_tmp_dir_validation_failure(invalid_tmp_dir):
    job = {
        "allocationPolicy": {"instances": [{"policy": {}}]},
        "taskGroups": [{"taskSpec": {}}],
    }
    with pytest.raises(
        ValueError,
        match="tmp_dir must be located in /mnt/disks/ and consist of a single name",
    ):
        add_tmp_dir(job, invalid_tmp_dir, 10)


from tests.helpers import make_sa_dict


def test_resolve_credentials_from_dict():
    import google.oauth2.service_account

    from gbatchkit.jobs import BATCH_SCOPES, _resolve_credentials

    sa_dict = make_sa_dict("sa-project-123")
    creds, project = _resolve_credentials(credentials=sa_dict)

    assert isinstance(creds, google.oauth2.service_account.Credentials)
    assert creds.scopes == BATCH_SCOPES
    assert project == "sa-project-123"


def test_resolve_credentials_from_object():
    import google.oauth2.service_account

    from gbatchkit.jobs import BATCH_SCOPES, _resolve_credentials

    sa_dict = make_sa_dict("obj-project-456")
    creds_obj = google.oauth2.service_account.Credentials.from_service_account_info(
        sa_dict, scopes=BATCH_SCOPES
    )
    creds, project = _resolve_credentials(credentials=creds_obj)

    assert creds is creds_obj
    assert project == "obj-project-456"


def test_resolve_credentials_project_precedence():
    from gbatchkit.jobs import _resolve_credentials

    sa_dict = make_sa_dict("sa-project")

    # 1. Explicit project takes precedence
    _, project1 = _resolve_credentials(credentials=sa_dict, project="explicit-project")
    assert project1 == "explicit-project"

    # 2. Credential project used when explicit project is None
    _, project2 = _resolve_credentials(credentials=sa_dict, project=None)
    assert project2 == "sa-project"

    # 3. Missing both raises ValueError
    mock_creds_no_proj = MagicMock(spec=google.auth.credentials.Credentials)
    del mock_creds_no_proj.project_id
    del mock_creds_no_proj.quota_project_id
    with pytest.raises(ValueError, match="Could not determine project"):
        _resolve_credentials(credentials=mock_creds_no_proj, project=None)


@patch("google.cloud.storage.Client")
@patch("google.cloud.batch_v1.BatchServiceClient")
@patch("smart_open.open")
def test_credentials_dict_authenticates_submit_and_task_write(
    mock_smart_open, mock_batch_client_cls, mock_storage_client_cls
):
    import google.oauth2.service_account

    mock_batch_client = MagicMock()
    mock_batch_client_cls.return_value = mock_batch_client
    mock_storage_client = MagicMock()
    mock_storage_client_cls.return_value = mock_storage_client

    sa_dict = make_sa_dict("dual-auth-project")

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    # Prepare multitask job with credentials dict
    prepare_multitask_job(
        job=job,
        working_directory="gs://my-bucket/jobs",
        tasks=[{"arg": "val"}],
        credentials=sa_dict,
    )

    mock_storage_client_cls.assert_called_once()
    _, storage_kwargs = mock_storage_client_cls.call_args
    assert storage_kwargs["project"] == "dual-auth-project"
    resolved_creds = storage_kwargs["credentials"]
    assert isinstance(resolved_creds, google.oauth2.service_account.Credentials)

    mock_smart_open.assert_called_once_with(
        "gs://my-bucket/jobs/tasks.json",
        "w",
        transport_params={"client": mock_storage_client},
    )

    # Submit job with credentials dict
    submit_job(job, job_id="test-job", region="us-central1", credentials=sa_dict)

    mock_batch_client_cls.assert_called_once()
    _, batch_kwargs = mock_batch_client_cls.call_args
    assert (
        batch_kwargs["credentials"].service_account_email
        == resolved_creds.service_account_email
    )
    assert batch_kwargs["credentials"].project_id == resolved_creds.project_id


@patch("google.cloud.batch_v1.BatchServiceClient")
def test_concurrent_calls_thread_safety(mock_batch_client_cls):
    import concurrent.futures

    sa_dict_a = make_sa_dict("project-a")
    sa_dict_b = make_sa_dict("project-b")

    job = {
        "taskGroups": [
            {
                "taskSpec": {
                    "runnables": [
                        {
                            "container": {
                                "imageUri": "test-image",
                                "entrypoint": "test-command",
                            }
                        }
                    ]
                },
                "taskCount": 1,
            }
        ]
    }

    def worker_a():
        submit_job(job, job_id="job-a", region="us-central1", credentials=sa_dict_a)

    def worker_b():
        submit_job(job, job_id="job-b", region="us-central1", credentials=sa_dict_b)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
        f_a = executor.submit(worker_a)
        f_b = executor.submit(worker_b)
        f_a.result()
        f_b.result()

    creds_seen = [
        call.kwargs["credentials"].service_account_email
        for call in mock_batch_client_cls.call_args_list
    ]
    assert len(creds_seen) == 2
    assert "test-sa@project-a.iam.gserviceaccount.com" in creds_seen
    assert "test-sa@project-b.iam.gserviceaccount.com" in creds_seen


# --- assign_task_files / write_task_files / naming / auth errors ---


def _two_runnable_job(task_count=2, names=None):
    runnables = [{"container": {}}, {"container": {}}]
    if names is not None:
        for r, name in zip(runnables, names):
            r["displayName"] = name
    return {
        "taskGroups": [
            {
                "taskSpec": {"runnables": runnables},
                "taskCount": task_count,
            }
        ]
    }


def _runnable_paths(job):
    return [
        r["environment"]["variables"]["GBATCHKIT_ARGS_PATH"]
        for r in job["taskGroups"][0]["taskSpec"]["runnables"]
    ]


@patch("gbatchkit.jobs.write_tasks")
@patch("smart_open.open")
def test_assign_task_files_shared_tasks_does_no_io(mock_open, mock_write):
    from gbatchkit.jobs import assign_task_files

    job = _two_runnable_job()
    tasks = [{"a": 1}, {"a": 2}]
    result = assign_task_files(job, "/d", tasks=tasks)

    assert result == [("/d/tasks.json", tasks)]
    env = job["taskGroups"][0]["taskSpec"]["environment"]["variables"]
    assert env["GBATCHKIT_ARGS_PATH"] == "/d/tasks.json"
    mock_write.assert_not_called()
    mock_open.assert_not_called()


@patch("gbatchkit.jobs.write_tasks")
@patch("smart_open.open")
def test_assign_task_files_runnable_tasks_does_no_io(mock_open, mock_write):
    from gbatchkit.jobs import assign_task_files

    job = _two_runnable_job()
    t0, t1 = [{"a": 1}, {"a": 2}], [{"b": 1}, {"b": 2}]
    result = assign_task_files(job, "/d", runnable_tasks=[t0, t1])

    assert result == [
        ("/d/runnable_0_tasks.json", t0),
        ("/d/runnable_1_tasks.json", t1),
    ]
    assert _runnable_paths(job) == [p for p, _ in result]
    mock_write.assert_not_called()
    mock_open.assert_not_called()


@patch("gbatchkit.jobs.write_tasks")
def test_assign_task_files_named_matches_regardless_of_key_order(mock_write):
    from gbatchkit.jobs import assign_task_files

    job = _two_runnable_job(names=("preprocess", "predict.v2-x"))
    t0, t1 = [{"a": 1}, {"a": 2}], [{"b": 1}, {"b": 2}]
    # Pass mapping keys in reverse order to verify matching is by displayName, not position.
    result = assign_task_files(
        job, "/d", runnable_tasks={"predict.v2-x": t1, "preprocess": t0}
    )

    assert result == [
        ("/d/preprocess_tasks.json", t0),
        ("/d/predict.v2-x_tasks.json", t1),
    ]
    assert _runnable_paths(job) == [p for p, _ in result]
    mock_write.assert_not_called()


def test_assign_task_files_named_rejects_unnamed_runnables():
    from gbatchkit.jobs import assign_task_files

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="displayName"):
        assign_task_files(
            _two_runnable_job(), "/d", runnable_tasks={"preprocess": t, "predict": t}
        )


def test_assign_task_files_named_rejects_mixed_named_and_unnamed_runnables():
    from gbatchkit.jobs import assign_task_files

    job = _two_runnable_job()
    job["taskGroups"][0]["taskSpec"]["runnables"][0]["displayName"] = "preprocess"
    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="Every runnable must have a displayName"):
        assign_task_files(job, "/d", runnable_tasks={"preprocess": t, "predict": t})


def test_assign_task_files_named_rejects_mismatched_keys():
    from gbatchkit.jobs import assign_task_files

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="must match runnable displayNames"):
        assign_task_files(
            _two_runnable_job(names=("preprocess", "predict")),
            "/d",
            runnable_tasks={"preprocess": t, "wrong": t},
        )


def test_assign_task_files_named_rejects_duplicate_runnable_display_names():
    from gbatchkit.jobs import assign_task_files

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="Runnable displayName values must be unique"):
        assign_task_files(
            _two_runnable_job(names=("dup", "dup")),
            "/d",
            runnable_tasks={"dup": t, "other": t},
        )


@pytest.mark.parametrize(
    "bad", ["a/b", "../x", "", ".", "..", "...", "has space", "a\\b", "é"]
)
def test_assign_task_files_rejects_unsafe_names(bad):
    from gbatchkit.jobs import assign_task_files

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="Invalid task file name"):
        assign_task_files(
            _two_runnable_job(names=(bad, "ok")),
            "/d",
            runnable_tasks={bad: t, "ok": t},
        )


def test_assign_task_files_rejects_unsafe_runnable_display_name():
    from gbatchkit.jobs import assign_task_files

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="Invalid runnable displayName 'a/b'"):
        assign_task_files(
            _two_runnable_job(names=("a/b", "ok")),
            "/d",
            runnable_tasks={"preprocess": t, "ok": t},
        )


def test_assign_task_files_named_rejects_too_few_keys():
    from gbatchkit.jobs import assign_task_files

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(
        ValueError,
        match=r"must match runnable displayNames \(missing=\['preprocess', 'predict'\], unexpected=\['only'\]\)",
    ):
        assign_task_files(
            _two_runnable_job(names=("preprocess", "predict")),
            "/d",
            runnable_tasks={"only": t},
        )


def test_assign_task_files_named_count_error_includes_name():
    from gbatchkit.jobs import assign_task_files

    two = [{"a": 1}, {"a": 2}]
    three = two + [{"a": 3}]
    with pytest.raises(ValueError, match=r"runnable 1 \('predict'\)"):
        assign_task_files(
            _two_runnable_job(names=("pre", "predict")),
            "/d",
            runnable_tasks={"pre": two, "predict": three},
        )


def test_assign_task_files_duplicate_names_rejected():
    # A dict can't hold duplicate keys, so exercise the check with a Mapping
    # that yields repeated keys.
    from collections.abc import Mapping

    from gbatchkit.jobs import assign_task_files

    class Dupes(Mapping):
        def __init__(self, items):
            self._items = items

        def __iter__(self):
            return (k for k, _ in self._items)

        def __len__(self):
            return len(self._items)

        def __getitem__(self, key):
            return next(v for k, v in self._items if k == key)

        def keys(self):
            return [k for k, _ in self._items]

        def values(self):
            return [v for _, v in self._items]

    t = [{"a": 1}, {"a": 2}]
    with pytest.raises(ValueError, match="unique"):
        assign_task_files(
            _two_runnable_job(names=("x", "y")),
            "/d",
            runnable_tasks=Dupes([("x", t), ("x", t)]),
        )


@patch("gbatchkit.jobs.write_tasks")
def test_write_task_files_passes_credentials(mock_write):
    from gbatchkit.jobs import write_task_files

    write_task_files(
        [("/d/a.json", [1]), ("/d/b.json", [2])], credentials="c", project="p"
    )
    assert mock_write.call_args_list == [
        (([1], "/d/a.json"), {"credentials": "c", "project": "p"}),
        (([2], "/d/b.json"), {"credentials": "c", "project": "p"}),
    ]


@patch("smart_open.open")
def test_prepare_multitask_job_named_runnable_tasks(mock_open):
    job = _two_runnable_job(names=("preprocess", "predict"))
    prepare_multitask_job(
        job,
        "/d",
        runnable_tasks={
            "predict": [{"b": 1}, {"b": 2}],
            "preprocess": [{"a": 1}, {"a": 2}],
        },
    )
    assert [c.args for c in mock_open.call_args_list] == [
        ("/d/preprocess_tasks.json", "w"),
        ("/d/predict_tasks.json", "w"),
    ]
    assert _runnable_paths(job) == [
        "/d/preprocess_tasks.json",
        "/d/predict_tasks.json",
    ]


def test_create_standard_job_named_runnables_and_proto_serialization():
    r1 = ContainerRunnable(image_uri="img1", entrypoint="py", commands=["a.py"])
    r2 = ContainerRunnable(image_uri="img2", entrypoint="py", commands=["b.py"])
    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(machine_type="n1-standard-1"),
        task_count=1,
        runnables={"preprocess": r1, "predict": r2},
    )
    assert r1.display_name is None  # original model not mutated
    runnables = job["taskGroups"][0]["taskSpec"]["runnables"]
    assert [r["displayName"] for r in runnables] == ["preprocess", "predict"]
    assert "display_name" not in runnables[0]["container"]

    # Verify GCP Batch proto accepts the serialized job with displayName
    proto_job = batch_v1.Job.from_json(json.dumps(job))
    assert [r.display_name for r in proto_job.task_groups[0].task_spec.runnables] == [
        "preprocess",
        "predict",
    ]


def test_create_standard_job_list_with_display_name():
    r = ContainerRunnable(
        image_uri="img1", entrypoint="py", commands=["a.py"], display_name="preprocess"
    )
    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(machine_type="n1-standard-1"),
        task_count=1,
        runnables=[r],
    )
    runnable_dict = job["taskGroups"][0]["taskSpec"]["runnables"][0]
    assert runnable_dict["displayName"] == "preprocess"
    assert "display_name" not in runnable_dict["container"]


def test_create_standard_job_mismatched_runnable_display_name_raises():
    r = ContainerRunnable(
        image_uri="img1", entrypoint="py", commands=["a.py"], display_name="other"
    )
    with pytest.raises(ValueError, match="does not match key"):
        create_standard_job(
            region="us-central1",
            compute_config=ComputeConfig(machine_type="n1-standard-1"),
            task_count=1,
            runnables={"preprocess": r},
        )


@patch("smart_open.open")
def test_prepare_multitask_job_unnamed_files_unchanged(mock_open):
    job = _two_runnable_job()
    t = [{"a": 1}, {"a": 2}]
    prepare_multitask_job(job, "/d", runnable_tasks=[t, t])
    assert [c.args for c in mock_open.call_args_list] == [
        ("/d/runnable_0_tasks.json", "w"),
        ("/d/runnable_1_tasks.json", "w"),
    ]


def test_resolve_credentials_adc_failure_chains_error():
    from google.auth.exceptions import DefaultCredentialsError

    from gbatchkit.jobs import _resolve_credentials

    err = DefaultCredentialsError("no adc here")
    with patch("google.auth.default", side_effect=err):
        with pytest.raises(ValueError, match="application-default login") as exc:
            _resolve_credentials()
    assert exc.value.__cause__ is err


def test_resolve_credentials_adc_failure_with_project_does_not_raise():
    from google.auth.exceptions import DefaultCredentialsError

    from gbatchkit.jobs import _resolve_credentials

    with patch("google.auth.default", side_effect=DefaultCredentialsError("x")):
        assert _resolve_credentials(project="p") == (None, "p")


def test_resolve_credentials_other_adc_errors_propagate():
    from gbatchkit.jobs import _resolve_credentials

    with patch("google.auth.default", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            _resolve_credentials(project="p")


def test_create_standard_job_tmp_dir_validation():
    runnables = [ContainerRunnable(image_uri="img", entrypoint="", commands=[])]
    compute = ComputeConfig()

    with pytest.raises(ValueError, match="tmp_dir_size_gb must be set"):
        create_standard_job(
            region="us-central1",
            compute_config=compute,
            task_count=1,
            runnables=runnables,
            tmp_dir="/mnt/disks/workspace",
        )

    with pytest.raises(
        ValueError, match="tmp_dir_size_gb cannot be set without tmp_dir"
    ):
        create_standard_job(
            region="us-central1",
            compute_config=compute,
            task_count=1,
            runnables=runnables,
            tmp_dir_size_gb=10,
        )

    with pytest.raises(ValueError, match="positive number"):
        create_standard_job(
            region="us-central1",
            compute_config=compute,
            task_count=1,
            runnables=runnables,
            tmp_dir="/mnt/disks/workspace",
            tmp_dir_size_gb=0,
        )

    with pytest.raises(ValueError, match="positive number"):
        create_standard_job(
            region="us-central1",
            compute_config=compute,
            task_count=1,
            runnables=runnables,
            tmp_dir="/mnt/disks/workspace",
            tmp_dir_size_gb=-5,
        )


@pytest.mark.parametrize(
    "bad_size", [None, True, False, 0, -1, -0.5, float("nan"), float("inf")]
)
def test_add_attached_disk_and_tmp_dir_reject_invalid_sizes(bad_size):
    job = {
        "taskGroups": [{"taskSpec": {}}],
        "allocationPolicy": {"instances": [{"policy": {}}]},
    }
    with pytest.raises(ValueError, match="positive number"):
        add_attached_disk(job, "disk-1", bad_size)

    with pytest.raises(ValueError, match="positive number"):
        add_tmp_dir(job, "/mnt/disks/workspace", bad_size)


def test_assign_task_files_strips_trailing_slashes():
    from gbatchkit.jobs import assign_task_files

    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(),
        task_count=1,
        runnables=[ContainerRunnable(image_uri="img", entrypoint="", commands=[])],
    )
    result = assign_task_files(job, "gs://my-bucket/jobs///", tasks=[{"a": 1}])
    assert result == [("gs://my-bucket/jobs/tasks.json", [{"a": 1}])]

    job_multi = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(),
        task_count=1,
        runnables=[
            ContainerRunnable(image_uri="img1", entrypoint="", commands=[]),
            ContainerRunnable(image_uri="img2", entrypoint="", commands=[]),
        ],
    )
    result_multi = assign_task_files(
        job_multi, "gs://my-bucket/jobs/", runnable_tasks=[[{"a": 1}], [{"b": 2}]]
    )
    assert [p for p, _ in result_multi] == [
        "gs://my-bucket/jobs/runnable_0_tasks.json",
        "gs://my-bucket/jobs/runnable_1_tasks.json",
    ]


@pytest.mark.parametrize("bad_dir", ["", "   ", "/", "///"])
def test_assign_task_files_rejects_empty_working_directory(bad_dir):
    from gbatchkit.jobs import assign_task_files

    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(),
        task_count=1,
        runnables=[ContainerRunnable(image_uri="img", entrypoint="", commands=[])],
    )
    with pytest.raises(ValueError, match="working_directory"):
        assign_task_files(job, bad_dir, tasks=[{"a": 1}])


def test_assign_task_files_empty_lists_is_not_none():
    from gbatchkit.jobs import assign_task_files

    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(),
        task_count=2,
        runnables=[ContainerRunnable(image_uri="img", entrypoint="", commands=[])],
    )

    with pytest.raises(ValueError, match="Need 2 tasks, got 0"):
        assign_task_files(job, "gs://bucket/dir", tasks=[])

    with pytest.raises(ValueError, match="Need tasks for each of 1 runnables, got 0"):
        assign_task_files(job, "gs://bucket/dir", runnable_tasks=[])

    with pytest.raises(ValueError, match="Specify tasks or runnable_tasks, not both"):
        assign_task_files(job, "gs://bucket/dir", tasks=[], runnable_tasks=[])


def test_create_standard_job_cpu_and_memory_resource():
    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(cpus=4, memory_gb=16),
        task_count=1,
        runnables=[ContainerRunnable(image_uri="img", entrypoint="", commands=[])],
    )

    policy = job["allocationPolicy"]["instances"][0]["policy"]
    assert "machineType" not in policy
    assert policy["provisioningModel"] == "SPOT"

    task_spec = job["taskGroups"][0]["taskSpec"]
    assert task_spec["computeResource"] == {"cpuMilli": 4000, "memoryMib": 16384}

    v1_job = batch_v1.Job.from_json(json.dumps(job))
    assert v1_job.allocation_policy.instances[0].policy.machine_type == ""
    assert v1_job.task_groups[0].task_spec.compute_resource.cpu_milli == 4000
    assert v1_job.task_groups[0].task_spec.compute_resource.memory_mib == 16384

    v1alpha_job = batch_v1alpha.Job.from_json(json.dumps(job))
    assert v1alpha_job.allocation_policy.instances[0].policy.machine_type == ""
    assert v1alpha_job.task_groups[0].task_spec.compute_resource.cpu_milli == 4000
    assert v1alpha_job.task_groups[0].task_spec.compute_resource.memory_mib == 16384


def test_create_standard_job_cpu_and_memory_with_gpu_and_fractions():
    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(
            cpus=0.5,
            memory_gb=1.5,
            provisioning_model="STANDARD",
            accelerator_type="nvidia-tesla-t4",
            accelerator_count=1,
        ),
        task_count=1,
        runnables=[ContainerRunnable(image_uri="img", entrypoint="", commands=[])],
    )

    instance = job["allocationPolicy"]["instances"][0]
    assert instance["installGpuDrivers"] is True
    policy = instance["policy"]
    assert "machineType" not in policy
    assert policy["provisioningModel"] == "STANDARD"
    assert policy["accelerators"] == [{"type": "nvidia-tesla-t4", "count": 1}]
    assert job["taskGroups"][0]["taskSpec"]["computeResource"] == {
        "cpuMilli": 500,
        "memoryMib": 1536,
    }

    v1_job = batch_v1.Job.from_json(json.dumps(job))
    assert v1_job.task_groups[0].task_spec.compute_resource.cpu_milli == 500
    assert v1_job.task_groups[0].task_spec.compute_resource.memory_mib == 1536
    assert (
        v1_job.allocation_policy.instances[0].policy.accelerators[0].type_
        == "nvidia-tesla-t4"
    )

    v1alpha_job = batch_v1alpha.Job.from_json(json.dumps(job))
    assert v1alpha_job.task_groups[0].task_spec.compute_resource.cpu_milli == 500
    assert v1alpha_job.task_groups[0].task_spec.compute_resource.memory_mib == 1536


def test_create_standard_job_machine_type_omits_compute_resource():
    job = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(machine_type="n1-standard-4"),
        task_count=1,
        runnables=[ContainerRunnable(image_uri="img", entrypoint="", commands=[])],
    )

    assert (
        job["allocationPolicy"]["instances"][0]["policy"]["machineType"]
        == "n1-standard-4"
    )
    assert "computeResource" not in job["taskGroups"][0]["taskSpec"]


def test_apply_allocation_policy_rejects_tiny_cpu_or_memory():
    from gbatchkit.jobs import apply_allocation_policy

    with pytest.raises(ValueError, match="milliCPU"):
        apply_allocation_policy(
            {"taskGroups": [{"taskSpec": {}}]},
            "us-central1",
            ComputeConfig(cpus=0.0001, memory_gb=1),
        )

    with pytest.raises(ValueError, match="MiB"):
        apply_allocation_policy(
            {"taskGroups": [{"taskSpec": {}}]},
            "us-central1",
            ComputeConfig(cpus=1, memory_gb=0.0001),
        )

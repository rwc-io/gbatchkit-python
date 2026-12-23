import pytest

from gbatchkit.types import parse_compute_config


def test_parse_compute_config():
    # Test with all parts specified
    config = parse_compute_config("n1-standard-8:SPOT+nvidia-tesla-t4:1")
    assert config.machine_type == "n1-standard-8"
    assert config.provisioning_model == "SPOT"
    assert config.accelerator_type == "nvidia-tesla-t4"
    assert config.accelerator_count == 1

    config = parse_compute_config("n1-standard-8:SPOT+nvidia-tesla-t4")
    assert config.accelerator_type == "nvidia-tesla-t4"
    assert config.accelerator_count == 1

    # Test with only machine type and provisioning model
    config = parse_compute_config("n1-standard-8:SPOT")
    assert config.machine_type == "n1-standard-8"
    assert config.provisioning_model == "SPOT"
    assert config.accelerator_type == ""
    assert config.accelerator_count == 0

    # Test with only machine type
    config = parse_compute_config("n1-standard-8")
    assert config.machine_type == "n1-standard-8"
    assert config.provisioning_model == "SPOT"
    assert config.accelerator_type == ""
    assert config.accelerator_count == 0

    # Test with empty string
    with pytest.raises(ValueError):
        parse_compute_config("")

    # Test with invalid format
    with pytest.raises(ValueError):
        parse_compute_config("invalid+format+string")
    with pytest.raises(ValueError):
        parse_compute_config("invalid:format:string")
    with pytest.raises(ValueError):
        parse_compute_config("n1-standard-4:SPOT+gpu:1:1")


def test_container_runnable_defaults_and_batch_v1_roundtrip():
    import json

    from google.cloud import batch_v1

    from gbatchkit.jobs import create_standard_job
    from gbatchkit.types import ComputeConfig, ContainerRunnable

    runnable = ContainerRunnable(image_uri="gcr.io/my-project/my-image:latest")
    assert runnable.entrypoint == ""
    assert runnable.commands == []

    job_dict = create_standard_job(
        region="us-central1",
        compute_config=ComputeConfig(),
        task_count=1,
        runnables=[runnable],
    )
    job_proto = batch_v1.Job.from_json(json.dumps(job_dict))
    container = job_proto.task_groups[0].task_spec.runnables[0].container
    assert container.image_uri == "gcr.io/my-project/my-image:latest"
    assert container.entrypoint == ""
    assert list(container.commands) == []

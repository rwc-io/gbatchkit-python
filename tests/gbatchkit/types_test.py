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


def test_compute_config_defaults_and_cpu_ram_validation():
    from gbatchkit.types import ComputeConfig

    default_cfg = ComputeConfig()
    assert default_cfg.machine_type == "n1-standard-1"
    assert default_cfg.cpus is None
    assert default_cfg.memory_gb is None

    empty_machine_cfg = ComputeConfig(machine_type="")
    assert empty_machine_cfg.machine_type == "n1-standard-1"

    cpu_ram_cfg = ComputeConfig(
        cpus=4,
        memory_gb=16,
        provisioning_model="STANDARD",
        accelerator_type="nvidia-tesla-t4",
        accelerator_count=1,
    )
    assert cpu_ram_cfg.machine_type is None
    assert cpu_ram_cfg.cpus == 4.0
    assert cpu_ram_cfg.memory_gb == 16.0
    assert cpu_ram_cfg.provisioning_model == "STANDARD"
    assert cpu_ram_cfg.accelerator_type == "nvidia-tesla-t4"
    assert cpu_ram_cfg.accelerator_count == 1

    # Mutual exclusion with machine_type
    with pytest.raises(ValueError, match="machine_type"):
        ComputeConfig(machine_type="n1-standard-4", cpus=4, memory_gb=16)
    with pytest.raises(ValueError, match="machine_type"):
        ComputeConfig(machine_type="n1-standard-4", cpus=4)
    with pytest.raises(ValueError, match="machine_type"):
        ComputeConfig(machine_type="n1-standard-4", memory_gb=16)

    # Half-specified CPU/memory
    with pytest.raises(ValueError, match="Both cpus and memory_gb"):
        ComputeConfig(cpus=4)
    with pytest.raises(ValueError, match="Both cpus and memory_gb"):
        ComputeConfig(memory_gb=16)

    # Non-positive, non-finite, and boolean values
    for bad_val in [0, -1, -0.5, float("nan"), float("inf"), True, False]:
        with pytest.raises(ValueError):
            ComputeConfig(cpus=bad_val, memory_gb=16)
        with pytest.raises(ValueError):
            ComputeConfig(cpus=4, memory_gb=bad_val)


def test_parse_compute_config_cpu_and_memory():
    cfg = parse_compute_config("4cpu,16gb")
    assert cfg.machine_type is None
    assert cfg.cpus == 4.0
    assert cfg.memory_gb == 16.0
    assert cfg.provisioning_model == "SPOT"
    assert cfg.accelerator_type == ""
    assert cfg.accelerator_count == 0

    cfg = parse_compute_config("0.5cpus,2g:STANDARD")
    assert cfg.machine_type is None
    assert cfg.cpus == 0.5
    assert cfg.memory_gb == 2.0
    assert cfg.provisioning_model == "STANDARD"

    cfg = parse_compute_config("4CPU,16GB:SPOT+nvidia-tesla-t4:1")
    assert cfg.machine_type is None
    assert cfg.cpus == 4.0
    assert cfg.memory_gb == 16.0
    assert cfg.provisioning_model == "SPOT"
    assert cfg.accelerator_type == "nvidia-tesla-t4"
    assert cfg.accelerator_count == 1

    cfg = parse_compute_config("2CPUs,8.5G+nvidia-tesla-l4")
    assert cfg.cpus == 2.0
    assert cfg.memory_gb == 8.5
    assert cfg.accelerator_type == "nvidia-tesla-l4"
    assert cfg.accelerator_count == 1

    for bad_spec in [
        "4cpu",
        "16gb",
        "4cpu,",
        ",16gb",
        "4cpu,16mb",
        "0cpu,16gb",
        "-2cpu,16gb",
        "4cpu,0gb",
        "4cpu,-1gb",
        "4cpu,16gb,extra",
        ":SPOT",
    ]:
        with pytest.raises(ValueError):
            parse_compute_config(bad_spec)

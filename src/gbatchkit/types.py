import math
import re
from enum import Enum
from typing import Mapping, Optional, Sequence, Union

from pydantic import BaseModel, Field, field_validator, model_validator


class DependencyType(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    FINISHED = "FINISHED"


# A list of job IDs (each must succeed), or a map of job ID -> condition.
JobDependencies = Union[Sequence[str], Mapping[str, Union[DependencyType, str]]]


class ComputeConfig(BaseModel):
    machine_type: Optional[str] = Field(
        default=None,
        title="Machine Type",
        description="The machine type to use for the job.",
    )
    cpus: Optional[float] = Field(
        default=None,
        title="CPUs",
        description="The number of vCPUs to request for automatic machine selection.",
    )
    memory_gb: Optional[float] = Field(
        default=None,
        title="Memory (GB)",
        description="The amount of memory in GB to request for automatic machine selection.",
    )
    provisioning_model: str = Field(
        default="SPOT",
        title="Provisioning Model",
        description="The provisioning model to use for the job.",
    )
    accelerator_count: int = Field(
        default=0,
        title="Accelerator Count",
        description="The number of accelerators to use for the job.",
    )
    accelerator_type: str = Field(
        default="",
        title="Accelerator Type",
        description="The type of accelerator to use for the job.",
    )

    @field_validator("cpus", "memory_gb", mode="before")
    @classmethod
    def _reject_bool_for_numeric_fields(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("CPU and memory values must be numbers, not booleans")
        return value

    @model_validator(mode="after")
    def _validate_compute_selection(self) -> "ComputeConfig":
        machine_type = (
            self.machine_type.strip() if self.machine_type is not None else None
        )
        has_machine_type = bool(machine_type)
        has_cpus = self.cpus is not None
        has_memory = self.memory_gb is not None

        if not has_machine_type and not has_cpus and not has_memory:
            self.machine_type = "n1-standard-1"
            return self

        if has_machine_type and (has_cpus or has_memory):
            raise ValueError(
                "machine_type cannot be specified together with cpus or memory_gb"
            )

        if has_cpus != has_memory:
            raise ValueError("Both cpus and memory_gb must be specified together")

        if has_machine_type:
            self.machine_type = machine_type
            return self

        # Both cpus and memory_gb are set here.
        self.machine_type = None
        assert self.cpus is not None and self.memory_gb is not None
        if not math.isfinite(self.cpus) or self.cpus <= 0:
            raise ValueError(f"cpus must be greater than 0, got {self.cpus!r}")
        if not math.isfinite(self.memory_gb) or self.memory_gb <= 0:
            raise ValueError(
                f"memory_gb must be greater than 0, got {self.memory_gb!r}"
            )
        return self


_CPU_SPEC_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*cpus?\s*$", re.IGNORECASE
)
_MEMORY_SPEC_RE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*gb?\s*$", re.IGNORECASE
)
_PARTIAL_RESOURCE_RE = re.compile(
    r"^\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*(?:cpus?|gb?)\s*$", re.IGNORECASE
)


# Parse strings in the format:
# <machine_type_or_resources>[:provisioning_model][+accelerator_type[:accelerator_count]]
# where <machine_type_or_resources> is either a GCE machine type (e.g., n1-standard-4)
# or a CPU/RAM specification (<cpus>cpu[s],<memory>g[b], e.g., 4cpu,16gb),
# and the provisioning model and accelerator are optional.
#
# Defaults:
#   - provisioning_model: SPOT
#   - accelerator_type: none
#   - accelerator_count: 0 (or 1, if accelerator_type is given)
def parse_compute_config(compute_str: str) -> ComputeConfig:
    compute_parts = compute_str.split("+")

    if len(compute_parts) == 1:
        compute_parts = [compute_parts[0], ""]
    elif len(compute_parts) > 2:
        raise ValueError("Invalid compute config format")

    if compute_parts[0] == "":
        raise ValueError("Machine type or CPU/memory specification is required")

    machine_parts = compute_parts[0].split(":")
    if len(machine_parts) == 1:
        machine_spec = machine_parts[0]
        provisioning_model = "SPOT"
    elif len(machine_parts) == 2:
        machine_spec, provisioning_model = machine_parts
    else:
        raise ValueError(f"Invalid machine type/provisioning model: {machine_parts}")

    if not machine_spec.strip():
        raise ValueError("Machine type or CPU/memory specification is required")

    machine_type: Optional[str] = None
    cpus: Optional[float] = None
    memory_gb: Optional[float] = None

    if "," in machine_spec:
        resource_parts = machine_spec.split(",")
        if len(resource_parts) != 2:
            raise ValueError(
                f"Invalid CPU/memory specification {machine_spec!r}. "
                "Expected '<cpus>cpu[s],<memory>g[b]'"
            )
        cpu_match = _CPU_SPEC_RE.fullmatch(resource_parts[0])
        mem_match = _MEMORY_SPEC_RE.fullmatch(resource_parts[1])
        if not cpu_match or not mem_match:
            raise ValueError(
                f"Invalid CPU/memory specification {machine_spec!r}. "
                "Expected '<cpus>cpu[s],<memory>g[b]'"
            )
        cpus = float(cpu_match.group(1))
        memory_gb = float(mem_match.group(1))
    elif _PARTIAL_RESOURCE_RE.fullmatch(machine_spec):
        raise ValueError(
            f"Partial CPU/memory specification {machine_spec!r}: "
            "both CPUs and memory must be specified (e.g., '4cpu,16gb')"
        )
    else:
        machine_type = machine_spec

    accelerator_parts = compute_parts[1].split(":")
    if len(accelerator_parts) == 1:
        accelerator_type = accelerator_parts[0]
        if accelerator_type:
            accelerator_count = 1
        else:
            accelerator_count = 0
    elif len(accelerator_parts) == 2:
        accelerator_type = accelerator_parts[0]
        accelerator_count = int(accelerator_parts[1] or 0)

        if accelerator_count > 0 and not accelerator_type:
            raise ValueError("Accelerator count specified without accelerator type")
    else:
        raise ValueError(f"Invalid accelerator type/count: {accelerator_parts}")

    # TODO: validate that machine_type is valid
    # TODO: validate that accelerator_type is valid
    # TODO: validate that machine_type + accelerator_type are valid together

    return ComputeConfig(
        machine_type=machine_type,
        cpus=cpus,
        memory_gb=memory_gb,
        provisioning_model=provisioning_model or "SPOT",
        accelerator_type=accelerator_type or "",
        accelerator_count=int(accelerator_count or 0),
    )


class NetworkInterfaceConfig(BaseModel):
    network: str = Field(
        default="",
        title="Network",
        description="The network to use for the job.",
    )
    subnetwork: str = Field(
        default="",
        title="Subnetwork",
        description="The subnetwork to use for the job.",
    )
    no_external_ip_address: bool = Field(
        default=False,
        title="No External IP Address",
        description="True if there is no external IP address on the VM.",
    )


class ServiceAccountConfig(BaseModel):
    email: str = Field(
        default="",
        title="Service Account Email",
        description="The email of the service account to use for the job.",
    )
    scopes: list[str] = Field(
        default_factory=list,
        title="Service Account Scopes",
        description="The scopes to use for the service account.",
    )


class Runnable(BaseModel):
    display_name: Optional[str] = Field(
        default=None,
        title="Display Name",
        description="Optional display name for the runnable.",
    )


class ContainerRunnable(Runnable):
    image_uri: str = Field(
        title="Container Image URI",
        description="The URI of the container image to use for the job.",
    )
    entrypoint: str = Field(
        default="",
        title="Entrypoint",
        description="The entrypoint to use for the container.",
    )
    commands: list[str] = Field(
        default_factory=list,
        title="Commands",
        description="The command arguments.",
    )

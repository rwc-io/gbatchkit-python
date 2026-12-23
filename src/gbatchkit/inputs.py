import argparse
import json
import os
import sys
import types
from typing import (
    Annotated,
    Any,
    Dict,
    List,
    Optional,
    Type,
    TypeVar,
    Union,
    get_args,
    get_origin,
)

import google.auth.credentials
import smart_open
from google.cloud import storage

from gbatchkit.jobs import _resolve_credentials

TaskArgsType = TypeVar("TaskArgsType")


def get_task_arguments(
    task_args_cls: Type[TaskArgsType] = None,
    args: List[str] = None,
    task_name: str = None,
    credentials: Optional[Union[google.auth.credentials.Credentials, dict]] = None,
    project: Optional[str] = None,
) -> Union[TaskArgsType, dict]:
    """
    Get task arguments from command line or environment variable.

    If arguments are provided alongside a task_args_cls, parse the arguments into an arguments
    object of the given type.

    If no arguments are provided, check the GBATCHKIT_ARGS_PATH environment
    variable. If present, treat it as a path to a json array of task arguments.
    Read the entry at the BATCH_TASK_INDEX. If provided, the task_args_cls is
    used to parse the input data.

    Lastly, if neither args nor the GBATCHKIT_ARGS_PATH environment variable are
    provided, attempt to parse from process command-line arguments. task_args_cls
    is required in this case.

    :param task_args_cls: A Pydantic model class defining the expected arguments.
        (Required if parsing from the command line.)
    :param args: Command line arguments to parse. If None, sys.argv[1:] is used.
    :param task_name: Name of the task. Used to print parsing help.
    :param credentials: Credentials object or parsed JSON dict for Google Auth.
    :param str project: GCP project ID.
    :return: Parsed arguments as a Pydantic model instance or dict.
    """
    args_path = os.environ.get("GBATCHKIT_ARGS_PATH", None)

    if args is not None and task_args_cls:
        # First priority: explicit args
        task_args = parse_cmdline_args(task_args_cls, task_name, args)
    elif args_path:
        # Second priority: environment variable
        task_args = get_batch_indexed_task(
            args_path, credentials=credentials, project=project
        )
    elif task_args_cls:
        # Third priority:
        args = sys.argv[1:] if args is None else args
        task_args = parse_cmdline_args(task_args_cls, task_name, args)
    else:
        raise ValueError(
            "Need GBATCHKIT_ARGS_PATH env, or task_args_cls to read from args"
        )

    if task_args_cls:
        return task_args_cls(**task_args)
    else:
        return task_args


def get_batch_indexed_task(
    tasks_spec_uri: str,
    credentials: Optional[Union[google.auth.credentials.Credentials, dict]] = None,
    project: Optional[str] = None,
) -> Dict:
    raw_index = os.environ.get("BATCH_TASK_INDEX")
    if raw_index is None or raw_index == "":
        raise ValueError("BATCH_TASK_INDEX environment variable is not set")
    try:
        task_index = int(raw_index)
    except ValueError as e:
        raise ValueError(
            f"BATCH_TASK_INDEX must be an integer, got {raw_index!r}"
        ) from e

    open_kwargs = {}
    if credentials is not None or project is not None:
        creds, resolved_project = _resolve_credentials(
            credentials=credentials, project=project
        )
        gcs_client = storage.Client(credentials=creds, project=resolved_project)
        open_kwargs["transport_params"] = {"client": gcs_client}

    with smart_open.open(tasks_spec_uri, "r", **open_kwargs) as tasks_spec_file:
        tasks_spec = json.load(tasks_spec_file)

    if not isinstance(tasks_spec, list):
        raise ValueError(
            f"Expected a JSON array in {tasks_spec_uri}, got {type(tasks_spec).__name__}"
        )
    if task_index < 0 or task_index >= len(tasks_spec):
        raise ValueError(
            f"BATCH_TASK_INDEX {task_index} is out of range for {len(tasks_spec)} tasks"
        )

    return tasks_spec[task_index]


def _is_list_annotation(annotation: Any) -> bool:
    origin = get_origin(annotation)
    if origin is Annotated:
        return _is_list_annotation(get_args(annotation)[0])
    if origin is Union or origin is types.UnionType:
        return any(
            _is_list_annotation(arg)
            for arg in get_args(annotation)
            if arg is not type(None)
        )
    return annotation is list or origin is list


def parse_cmdline_args(
    task_args_cls: Type[TaskArgsType] = None,
    task_name: str = None,
    args: List[str] = None,
) -> dict[str, Any]:
    """
    Parse command line arguments.

    :param task_args_cls: A Pydantic model class defining the expected arguments. (Required if parsing from the command line.)
    :param task_name: Name of the task. Used to print parsing help.
    :param args: Command line arguments to parse. If None, sys.argv[1:] is used.
    :return: Parsed arguments as a dictionary for Pydantic model construction.
    """
    if task_args_cls is None:
        raise ValueError("task_args_cls is required")

    task_name = task_name or task_args_cls.__name__ or "task"

    model_fields = task_args_cls.model_fields

    parser = argparse.ArgumentParser(task_name)

    for key, field in model_fields.items():
        add_argument_kwargs: dict[str, Any] = {
            "help": field.description,
            "required": field.is_required(),
        }
        if _is_list_annotation(field.annotation):
            add_argument_kwargs["nargs"] = "*"
        parser.add_argument(f"--{key}", **add_argument_kwargs)

    parsed_args = parser.parse_args(args)
    return {k: v for k, v in vars(parsed_args).items() if v is not None}

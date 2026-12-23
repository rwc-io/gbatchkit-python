import subprocess
import sys
from pathlib import Path

import gbatchkit


def test_version_is_exposed():
    assert isinstance(gbatchkit.__version__, str)
    assert gbatchkit.__version__ != ""
    assert gbatchkit.__all__ == ["__version__"]


def test_import_gbatchkit_avoids_eager_gcp_imports():
    code = (
        "import sys, gbatchkit; "
        "assert 'google.cloud.batch_v1' not in sys.modules; "
        "assert 'google.cloud.storage' not in sys.modules"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_py_typed_marker_exists():
    py_typed = Path(gbatchkit.__file__).parent / "py.typed"
    assert py_typed.is_file()

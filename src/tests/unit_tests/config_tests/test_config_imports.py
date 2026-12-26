import concurrent.futures
import os
import pkgutil
import subprocess
import sys
from pathlib import Path

_SRC_ROOT = str(Path(__file__).resolve().parents[3])


def _discover_modules(package: str) -> list[str]:
    pkg_dir = os.path.join(_SRC_ROOT, *package.split("."))
    return [m.name for m in pkgutil.walk_packages([pkg_dir], prefix=f"{package}.")]


def _import_in_subprocess(module_name: str) -> tuple[str, int, str]:
    env = os.environ.copy()
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{_SRC_ROOT}{os.pathsep}{existing_pp}" if existing_pp else _SRC_ROOT
    proc = subprocess.run(
        [sys.executable, "-c", f"import {module_name}"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    return module_name, proc.returncode, proc.stderr.strip()


def test_config_and_common_modules_import_standalone():
    modules = _discover_modules("quickapp.config") + _discover_modules("quickapp.common")
    assert modules

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(_import_in_subprocess, modules))

    failures = [(name, err) for name, rc, err in results if rc != 0]
    assert not failures, "\n".join(f"{name}:\n{err}" for name, err in failures)

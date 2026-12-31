"""Run the actual .ino with scripted pins and a virtual clock."""
from pathlib import Path
import shutil
import subprocess
import pytest


@pytest.mark.parametrize("stroke", [0, 1024])
def test_uno_interlocks(stroke, tmp_path):
    compiler = shutil.which("c++")
    if not compiler:
        pytest.skip("C++ compiler unavailable")
    src = Path(__file__).parent / "uno"
    target = tmp_path / "bench"
    subprocess.run([compiler, "-std=c++11", f"-DTRAVEL_STEPS={stroke}", "-I", str(src),
                    str(src / "bench.cpp"), "-o", str(target)], check=True)
    subprocess.run([str(target)], check=True, timeout=5)

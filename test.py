#!/usr/bin/env python3
"""Assemble each program, run it in the emulator, compare output with the expected text."""
import subprocess, sys, os

TESTS = {
    "fib":       "0 1 1 2 3 5 8 13 21 34 \n",
    "factorial": "120\n",
    "bubblesort": "1 3 5 7 9 \n",
    "edgecases": "-4 15 1 0 0 305419896 -559038737 -1 255 \n",
}

failed = 0
for name, expected in TESTS.items():
    src, binf = f"programs/{name}.s", f"build/{name}.bin"
    os.makedirs("build", exist_ok=True)
    subprocess.run([sys.executable, "asm.py", src, binf], check=True, capture_output=True)
    r = subprocess.run(["./emu", binf], capture_output=True, text=True)
    ok = r.stdout == expected and r.returncode == 0
    print(f"{'PASS' if ok else 'FAIL'}  {name}")
    if not ok:
        failed += 1
        print(f"   expected: {expected!r}\n   got:      {r.stdout!r}\n   stderr:   {r.stderr.strip()}")
sys.exit(1 if failed else 0)

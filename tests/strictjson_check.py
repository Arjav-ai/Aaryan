"""The safety check must catch a data file the page cannot read (NaN/Infinity). Run: PYTHONPATH=src python3 tests/strictjson_check.py"""
import os, shutil, sys, tempfile
from pathlib import Path
from betsuggester import check_outputs as C
tmp = Path(tempfile.mkdtemp()); (tmp / "data").mkdir(); cwd = os.getcwd(); os.chdir(tmp)
try:
    Path("data/results.json").write_text('{"a": 1, "b": NaN}'); Path("data/live.json").write_text('{"x": [1, 2]}')
    p = C.strict_json_problems()
    ok1 = len(p) == 1 and "results.json" in p[0]
    Path("data/results.json").write_text('{"a": 1, "b": null}')
    ok2 = C.strict_json_problems() == []
finally:
    os.chdir(cwd); shutil.rmtree(tmp)
print("PASS a file with NaN is caught" if ok1 else "FAIL NaN not caught"); print("PASS clean files pass" if ok2 else "FAIL clean file flagged")
print("all passed" if ok1 and ok2 else "failed"); sys.exit(0 if ok1 and ok2 else 1)

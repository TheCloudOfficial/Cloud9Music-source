"""Cloud Catch and Stems save their lists from several threads at once without tripping over each other.

Before the fix, two saves at the same moment shared setid.tmp (or stems.tmp): the first moved it into place and the
second failed with FileNotFoundError ("setid.tmp -> setid.json"), losing that save.
Run: .venv/bin/python -m unittest tests.test_saves
"""
import contextlib
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import setid  # noqa: E402
import stems  # noqa: E402


def hammer(save, threads: int = 12, times: int = 60) -> list[Exception]:
    errors: list[Exception] = []
    start = threading.Barrier(threads)

    def run():
        start.wait()
        for _ in range(times):
            try:
                save()
            except Exception as e:  # noqa: BLE001
                errors.append(e)

    ts = [threading.Thread(target=run) for _ in range(threads)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    return errors


class Saves(unittest.TestCase):
    def check(self, module, save, name):
        saved = dict(module.CTX)
        with tempfile.TemporaryDirectory() as d:
            jobs = {str(i): {"id": str(i), "title": "x" * 2000, "status": "done"} for i in range(50)}
            module.CTX.update(file=Path(d) / f"{name}.json", jobs=jobs, lock=threading.Lock())
            try:
                with contextlib.redirect_stderr(io.StringIO()) as said:      # a failed save is only written to the log
                    self.assertEqual(hammer(save), [])
                self.assertEqual(said.getvalue(), "")
                self.assertEqual(len(json.loads((Path(d) / f"{name}.json").read_text())), 50)
            finally:
                module.CTX.clear()
                module.CTX.update(saved)

    def test_cloud_catch(self):
        self.check(setid, setid._save, "setid")

    def test_stems(self):
        self.check(stems, stems._save_jobs, "stems")


if __name__ == "__main__":
    unittest.main()

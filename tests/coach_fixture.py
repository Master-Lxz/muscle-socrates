"""真实 CLI + 临时桌面项目，禁止访问用户档案。"""

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import socrates


class Sandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="muscle-test-")
        self.addCleanup(temp.cleanup)
        self.root = pathlib.Path(temp.name)
        (self.root / "config").mkdir()
        shutil.copy(ROOT / "config" / "exercise_aliases.json", self.root / "config")
        (self.root / "assets").mkdir()
        shutil.copy(ROOT / "assets" / "report.css", self.root / "assets")
        change = patch.object(socrates, "ROOT", self.root)
        change.start()
        self.addCleanup(change.stop)

    def date(self, days_ago=0):
        return (dt.date.today() - dt.timedelta(days=days_ago)).isoformat()

    def cli(self, *args, rc=0):
        out = io.StringIO()
        with patch.object(sys, "argv", ["socrates", *map(str, args)]), contextlib.redirect_stdout(out):
            code = socrates.main()
        self.assertEqual(code, rc, (args, out.getvalue()[:800]))
        return json.loads(out.getvalue())

    def log(self, ago, reps="12,12", kg=60, rir=2, *, exercise="卧推", **metadata):
        fields = dict(apparatus="杠铃架1", rom="触胸", rest_s=90, assisted="no", tempo="2-0-1")
        fields.update(metadata)
        args = ["log", "add", exercise, "--kg", kg, "--reps", reps, "--date", self.date(ago)]
        if rir is not None:
            args.extend(["--rir", rir])
        for k, v in fields.items():
            if v is not None:
                args.extend(["--" + k.replace("_", "-"), v])
        return self.cli(*args)["record"]["id"]

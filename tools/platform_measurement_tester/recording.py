"""Incremental recovery CSVs, independent of plot and final export."""
import csv
from datetime import datetime
from pathlib import Path
import os
import shutil
import tempfile
import uuid

from .saved_runs import export_stem


class Recording:
    def __init__(self, directory, fields):
        self.directory = Path(directory)
        self.fields = fields
        self.stream_path = self.directory / "full.csv"
        self.snapshot_path = self.directory / "snapshots.csv"
        self.steps_path = self.directory / "pressure_steps.csv"
        self.stream = self.writer = None
        self.samples = self.snapshots = self.steps = 0
        self.first_utc = self.last_utc = ""
        self.exported = set()

    @classmethod
    def create(cls, root, fields):
        folder = Path(root) / (datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6])
        folder.mkdir(parents=True, exist_ok=False)
        return cls(folder, fields)

    def start(self):
        self.stream = self.stream_path.open("x", newline="", encoding="utf-8")
        try:
            self.writer = csv.DictWriter(self.stream, self.fields)
            self.writer.writeheader()
            self.stream.flush()
        except BaseException:
            self.stop()
            raise

    def append(self, row):
        if self.writer is None:
            raise RuntimeError("Recording not started")
        self.writer.writerow(row)
        self.stream.flush()
        self.exported.discard("full")
        self.samples += 1
        self.first_utc = self.first_utc or row["utc"]
        self.last_utc = row["utc"]

    def snapshot(self, row):
        with self.snapshot_path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, self.fields)
            if f.tell() == 0:
                writer.writeheader()
            writer.writerow(row)
            f.flush()
        self.exported.discard("snapshots")
        self.snapshots += 1

    def step(self, row):
        with self.steps_path.open("a", newline="", encoding="utf-8") as f:
            writer=csv.DictWriter(f,self.fields)
            if f.tell()==0:writer.writeheader()
            writer.writerow(row);f.flush()
        self.exported.discard("steps")
        self.steps+=1

    def read_steps(self):
        if not self.steps_path.exists():return []
        with self.steps_path.open(newline="",encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def stop(self):
        try:
            if self.stream:
                self.stream.close()
        finally:
            self.stream = self.writer = None

    def read_snapshots(self):
        if not self.snapshot_path.exists():
            return []
        with self.snapshot_path.open(newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def restore_stats(self):
        if self.stream_path.exists():
            with self.stream_path.open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    self.samples += 1
                    self.first_utc = self.first_utc or row.get("utc", "")
                    self.last_utc = row.get("utc", "")
        self.snapshots = len(self.read_snapshots())
        self.steps = len(self.read_steps())

    def export(self, kind, target, *, allow_active=False):
        if self.stream:
            if not allow_active:
                raise ValueError("Stop recording before exporting")
            # This is a point-in-time copy, called in the GUI thread between
            # timer callbacks. Do not close or interrupt the recovery log.
            self.stream.flush()
        source = {"full": self.stream_path, "snapshots": self.snapshot_path, "steps":self.steps_path}[kind]
        target = Path(target).resolve()
        if not source.is_file():
            raise ValueError("No data of this type")
        if target.is_relative_to(self.directory.parent.resolve()):
            raise ValueError("Choose an export location outside the recovery folder")
        # Replace only after copy completes. Recovery original is never moved/deleted.
        fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".measurement_", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as out, source.open("rb") as inp:
                shutil.copyfileobj(inp, out)
                out.flush()
            os.replace(tmp, target)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        self.exported.add(kind)

    def export_name(self):
        try:
            return export_stem(self.directory.name, self.read_steps())
        except (OSError, ValueError, csv.Error):
            # Metadata must never prevent saving recovery data.
            return self.directory.name

    def export_test_copy(self, destination):
        """Copy available test CSVs to a new session folder, even mid-session.

        Caller must ensure a paused/nonmoving test state and invoke this
        synchronously on the recording's owning thread.
        """
        destination=Path(destination).resolve()
        if destination.is_relative_to(self.directory.parent.resolve()):
            raise ValueError("Choose an export location outside the recovery folder")
        kinds=[(kind,path) for kind,path in (("full",self.stream_path),("steps",self.steps_path))
               if path.is_file()]
        if not kinds:
            raise ValueError("No test CSVs recorded yet")
        # Never overwrite a previous partial export.
        name=self.export_name()
        for i in range(10000):
            folder=destination/(name+(f"_{i}" if i else ""))
            try:
                folder.mkdir()
                break
            except FileExistsError:
                continue
        else:
            raise ValueError("Too many copies in the selected directory")
        for kind,path in kinds:
            try:
                self.export(kind,folder/path.name,allow_active=True)
            except (OSError,ValueError) as ex:
                raise OSError(f"Copy incomplete in {folder}: {ex}; recovery originals retained") from ex
        return folder

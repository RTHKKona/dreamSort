# install worker

import os
import filecmp
import shutil
import time

from ..gamebanana.policy import manifest_at_root, write_generated_manifest
from ..helpers.archive import safe_extract
from ..helpers.layout import classify_layout, find_mod_root, sanitize_name
from ..install.commit import commit_mod
from .thread_worker import Worker

try:
    import py7zr
    PY7ZR_SUPPORT = True
except ImportError:  # optional dependency
    py7zr = None
    PY7ZR_SUPPORT = False

REPORT_INTERVAL = 0.04


class InstallWorker(Worker):
    # extract staged archives, then commit them into place

    def __init__(self, jobs):
        super().__init__(lambda: None)
        self.jobs = list(jobs)

    @staticmethod
    def _count_tree(path):
        total = 0
        for _root, _dirs, files in os.walk(path):
            total += len(files)
        return total

    def _copy_tree(self, src, dest, report):
        total = self._count_tree(src) or 1
        done = [0]

        def copy_file(source, target, *, follow_symlinks=True):
            shutil.copy2(source, target, follow_symlinks=follow_symlinks)
            done[0] += 1
            report(done[0], total)

        shutil.copytree(src, dest, dirs_exist_ok=True,
                        copy_function=copy_file)

    def _reporter(self, index, total, label):
        # one flat 0..1 bar across every job
        base = (index - 1) / float(total or 1)
        span = 1.0 / float(total or 1)
        last = [0.0]

        def report(done, of):
            part = (float(done) / of) if of else 0.0
            value = base + min(max(part, 0.0), 1.0) * span
            now = time.monotonic()
            if value < 1.0 and now - last[0] < REPORT_INTERVAL:
                return
            last[0] = now
            self.progress.emit({"index": index, "total": total,
                                "text": label, "fraction": value})

        return report

    def _run_job(self, job, report):
        kind = job["kind"]
        src = job.get("src") if kind == "combined" else job["src"]
        dest = job["dest"]
        os.makedirs(dest, exist_ok=True)

        if kind == "combined":
            for component in job["components"]:
                self._run_job(component, report)
                source = (component["dest"] if component.get("allow_module")
                          else find_mod_root(component["dest"])["source"])
                for root, dirs, files in os.walk(source):
                    relative = os.path.relpath(root, source)
                    target = dest if relative == "." else os.path.join(dest, relative)
                    os.makedirs(target, exist_ok=True)
                    for name in files:
                        src_file = os.path.join(root, name)
                        dest_file = os.path.join(target, name)
                        if os.path.exists(dest_file):
                            if not filecmp.cmp(src_file, dest_file, shallow=False):
                                raise ValueError(
                                    "Selected archives contain conflicting files: %s"
                                    % os.path.relpath(dest_file, dest))
                        else:
                            shutil.copy2(src_file, dest_file)
        elif kind in ("zip", "7z", "rar"):
            safe_extract(src, dest, allow_scripts=bool(job.get("allow_scripts")),
                         progress=report,
                         member_prefix=job.get("member_prefix"),
                         member_paths=job.get("member_paths"),
                         allow_module=bool(job.get("allow_module")))
        elif kind == "copy_tree":
            self._copy_tree(src, dest, report)
        elif kind == "copy_file":
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(src, dest)
            report(1, 1)
        else:
            raise ValueError("unknown install job kind: %r" % (kind,))

    def _commit_job(self, job):
        commit = job.get("commit")
        if not commit:
            return None
        install_kind = commit.get("install_kind", "mod")
        layout = find_mod_root(job["dest"])
        source = job["dest"] if install_kind == "module" else layout["source"]
        if (install_kind != "module"
                and job.get("generate_manifest")
                and not manifest_at_root(source)):
            metadata = commit.get("manifest_metadata") or {}
            write_generated_manifest(source, metadata)
        if job.get("require_manifest") and not manifest_at_root(source):
            raise ValueError(
                "no manifest.json or manifest.txt at the mod root; "
                "GameBanana installs need one")
        if install_kind == "module":
            module_name = commit.get("module_name") or commit.get("dest_name")
            if (not module_name or module_name.startswith(".")
                    or not all(character.isascii()
                               and (character.isalnum()
                                    or character in "-_.")
                               for character in module_name)
                    or sanitize_name(module_name) != module_name):
                raise ValueError(
                    "the Recomp Module name must use only letters, digits, "
                    "hyphens, underscores or periods.")
            if not any(os.path.isfile(os.path.join(
                    source, module_name + extension))
                    for extension in (".dll", ".so")):
                raise ValueError(
                    "the Recomp Module archive must contain "
                    "%s.dll or %s.so at its root"
                    % (module_name, module_name))
        replace_existing = bool(commit.get("replace_existing"))
        if replace_existing:
            dest_name = commit["dest_name"]
        else:
            dest_name = (
                commit.get("module_name") if install_kind == "module" else
                commit.get("display_name") or layout["name"]
                or commit.get("dest_name"))
            dest_name = sanitize_name(dest_name)
        job["layout_kind"] = classify_layout(source)
        return commit_mod(source, commit["target_dir"], dest_name,
                          record=commit.get("record"),
                          preserve_name=replace_existing)

    def work(self):
        try:
            done = []
            errors = []
            total = len(self.jobs)
            for index, job in enumerate(self.jobs, 1):
                label = job.get("label") or os.path.basename(job.get("src", ""))
                report = self._reporter(index, total, label)
                report(0, 1)
                try:
                    self._run_job(job, report)
                    job["final_dest"] = self._commit_job(job)
                except Exception as exc:  # surfaced to the user
                    errors.append("Could not install '%s':\n%s" % (label, exc))
                    continue
                done.append(job)
            self.finished.emit({"done": done, "errors": errors})
        except Exception as exc:
            self.fail(exc)

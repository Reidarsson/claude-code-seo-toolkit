#!/usr/bin/env python3
"""Runs every script's offline selftest. No keys, no network, no cost. Exit code 1 if one fails."""
import ast, os, pathlib, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"}
for k in ("GSC_KEY_FILE", "GOOGLE_APPLICATION_CREDENTIALS", "DATAFORSEO_LOGIN", "DATAFORSEO_PASSWORD"):
    env.pop(k, None)
ok, failed, parsed = 0, [], 0
with tempfile.TemporaryDirectory() as tmp:                    # work on a copy, so a test can't touch your data
    for folder in sorted(p for p in ROOT.iterdir() if p.is_dir() and p.name[:2].isdigit()):
        copy = pathlib.Path(tmp, folder.name)
        shutil.copytree(folder, copy, ignore=shutil.ignore_patterns("*.db", "__pycache__"))
        for f in sorted(copy.rglob("*.py")):
            name, src = f.relative_to(tmp).as_posix(), f.read_text(encoding="utf-8")
            ast.parse(src, name)
            if "selftest" not in src:
                parsed += 1
                print(f"  syntax only  {name}")
                continue
            r = subprocess.run([sys.executable, f.name, "selftest"], cwd=f.parent, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
            if r.returncode:
                failed.append(name)
                print(f"FAILED         {name}\n{r.stdout.decode('utf-8', 'replace')[-1500:]}")
            else:
                ok += 1
                print(f"  ok           {name}")
print(f"\n{ok} passed, {parsed} without a selftest, {len(failed)} failed")
sys.exit(bool(failed))

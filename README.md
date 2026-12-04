# nucleo-f767-edge-ml

Measured study of ML on a Cortex-M7 (NUCLEO-F767ZI). Work in progress: see
[PROGRESS.md](PROGRESS.md). No ML results have been measured yet.

```sh
git clone --depth 1 <url> && cd nucleo-f767-edge-ml
scripts/setup.sh                       # submodules + Python venv
scripts/flash_c.sh bringup             # build, flash, reset
host/.venv/bin/python host/monitor.py --reset
```

Toolchain: [docs/TOOLCHAIN.md](docs/TOOLCHAIN.md).

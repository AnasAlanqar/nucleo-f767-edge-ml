#!/usr/bin/env python3
"""Which test images were in COCO 2014 train, the stock model's training split?

Asks the COCO image server whether each val2017 file exists under train2014 and
under val2014 (headers only).
"""
import concurrent.futures as cf
import pathlib
import time
import urllib.error
import urllib.request

import numpy as np


def exists(split, name):
    req = urllib.request.Request(
        f"http://images.cocodataset.org/{split}/COCO_{split}_{name}", method="HEAD")
    for attempt in range(5):
        try:
            urllib.request.urlopen(req, timeout=30).close()
            return True
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return False
        except OSError:
            pass
        time.sleep(2 ** attempt)
    raise RuntimeError(f"no answer for {split}/{name}")


names = [str(n) for n in np.load(pathlib.Path.home() / "nucleo-ml-data/test.npz")["name"]]
with cf.ThreadPoolExecutor(32) as pool:
    for split in ("train2014", "val2014"):
        found = sum(pool.map(lambda n: exists(split, n), names))
        print(f"{split}: {found} of {len(names)} test images")

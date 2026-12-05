#!/usr/bin/env python3
"""COCO 2017 -> 96x96 grayscale person / no-person arrays.

Same centre crop and resize as host/live_demo.py. Label (Visual Wake Words rule,
applied to the crop): person if one person box covers more than 0.5 % of it.
Originals are not kept. Test = all of val2017; train = a seeded sample of train2017.
"""
import argparse
import concurrent.futures as cf
import json
import pathlib
import random
import time
import urllib.request
import zipfile

import cv2
import numpy as np

URL = "http://images.cocodataset.org"


def labels(ann_zip, split):
    with zipfile.ZipFile(ann_zip) as z:
        d = json.load(z.open(f"annotations/instances_{split}.json"))
    size = {i["id"]: (i["width"], i["height"], i["file_name"]) for i in d["images"]}
    positive = set()
    for a in d["annotations"]:
        if a["category_id"] != 1:
            continue
        w, h, _ = size[a["image_id"]]
        s = min(w, h)
        x0, y0 = (w - s) // 2, (h - s) // 2
        x, y, bw, bh = a["bbox"]
        iw = max(0, min(x + bw, x0 + s) - max(x, x0))
        ih = max(0, min(y + bh, y0 + s) - max(y, y0))
        if iw * ih > 0.005 * s * s:
            positive.add(a["image_id"])
    return [(name, int(i in positive)) for i, (_, _, name) in sorted(size.items())]


def fetch(split, name):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(f"{URL}/{split}/{name}", timeout=30) as r:
                raw = np.frombuffer(r.read(), np.uint8)
            img = cv2.imdecode(raw, cv2.IMREAD_COLOR)
            h, w = img.shape[:2]
            s = min(h, w)
            crop = img[(h - s) // 2:(h + s) // 2, (w - s) // 2:(w + s) // 2]
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            return cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)
        except Exception:
            time.sleep(2 ** attempt)
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", default=str(pathlib.Path.home() / "nucleo-ml-data"))
    ap.add_argument("--train-images", type=int, default=100000)
    args = ap.parse_args()
    data = pathlib.Path(args.data)
    ann = data / "annotations_trainval2017.zip"
    if not ann.exists():
        urllib.request.urlretrieve(f"{URL}/annotations/{ann.name}", ann)
    for out, split, limit in [("test", "val2017", None), ("train", "train2017", args.train_images)]:
        items = labels(ann, split)
        if limit:
            random.Random(0).shuffle(items)
            items = items[:limit]
        with cf.ThreadPoolExecutor(32) as pool:
            images = []
            for n, img in enumerate(pool.map(lambda it: fetch(split, it[0]), items), 1):
                images.append(img)
                if n % 5000 == 0:
                    print(out, n, "/", len(items), flush=True)
        keep = [i for i, img in enumerate(images) if img is not None]
        np.savez(data / f"{out}.npz", x=np.stack([images[i] for i in keep]),
                 y=np.array([items[i][1] for i in keep], np.uint8),
                 name=np.array([items[i][0] for i in keep]))
        print(out, "saved", len(keep), "failed", len(items) - len(keep),
              "person fraction", round(float(np.mean([items[i][1] for i in keep])), 3), flush=True)


if __name__ == "__main__":
    main()

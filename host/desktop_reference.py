#!/usr/bin/env python3
"""Run the same models and inputs in desktop TensorFlow Lite.

Writes results/desktop_reference.csv. Uses the builtin reference kernels (no
XNNPACK delegate) so the numbers are the TFLite definition of each op.
"""
import csv
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "models"))
import make_assets  # noqa: E402


def interpreter(path):
    """tflite-runtime if installed (needed for person_detect), else TensorFlow."""
    try:
        from tflite_runtime import interpreter as rt
        return (rt.Interpreter(model_path=path,
                               experimental_op_resolver_type=rt.OpResolverType.BUILTIN_REF),
                f"tflite-runtime {rt.__version__ if hasattr(rt, '__version__') else ''}".strip())
    except ImportError:
        import tensorflow as tf
        return (tf.lite.Interpreter(
            model_path=path,
            experimental_op_resolver_type=tf.lite.experimental.OpResolverType.BUILTIN_REF),
            f"tensorflow {tf.__version__}")


def run(model, inputs):
    it, name = interpreter(str(ROOT / "models" / model))
    it.allocate_tensors()
    i, o = it.get_input_details()[0], it.get_output_details()[0]
    for x in inputs:
        it.set_tensor(i["index"], x.reshape(i["shape"]))
        it.invoke()
        yield it.get_tensor(o["index"]).reshape(-1).tolist(), name


def main():
    rows = []
    sine = [np.array([v]) for v in make_assets.sine_inputs()]
    images = [make_assets.image_input(n) for n in make_assets.IMAGES]
    for model, file, inputs in [("sine", "hello_world_int8.tflite", sine),
                                ("person", "person_detect.tflite", images)]:
        try:
            for idx, (out, name) in enumerate(run(file, inputs)):
                rows.append((model, idx, " ".join(map(str, out)), name))
        except ValueError as e:
            # TensorFlow 2.21 rejects this old model's bias quantisation metadata.
            print(f"NOT MEASURED: {model} could not be loaded on the desktop: {str(e)[:120]}")
    path = ROOT / "results" / "desktop_reference.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["model", "input_index", "outputs_int8", "interpreter"])
        w.writerows(rows)
    print("written", path, f"({len(rows)} rows)")


if __name__ == "__main__":
    main()

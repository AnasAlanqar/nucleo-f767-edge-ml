#!/usr/bin/env python3
"""personnet.pt -> int8 (QDQ) ONNX for ST Edge AI, calibrated on training images."""
import sys

import numpy as np
import onnxruntime as ort
import torch
from onnxruntime.quantization import (CalibrationDataReader, QuantFormat, QuantType,
                                      quantize_static)
from onnxruntime.quantization.shape_inference import quant_pre_process

import export_executorch as e
import train as t


class Calibration(CalibrationDataReader):
    def __init__(self, images):
        self.it = iter({"image": t.scale_input(torch.from_numpy(i[None, None])).numpy()} for i in images)

    def get_next(self):
        return next(self.it, None)


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "personnet"
    ckpt = torch.load(t.DATA / f"{name}.pt", map_location="cpu")
    net = t.PersonNet(ckpt["width"]).eval()
    net.load_state_dict(ckpt["state"])
    fp, pre, q = (str(t.DATA / f"{name}{s}.onnx") for s in ("_float", "_pre", "_int8"))
    torch.onnx.export(e.ConvHead(net).eval(), (torch.zeros(1, 1, 96, 96),), fp, input_names=["image"],
                      output_names=["logits"], opset_version=17, dynamo=False)
    quant_pre_process(fp, pre)
    quantize_static(pre, q, Calibration(np.load(t.DATA / "train.npz")["x"][5000:6000]),
                    quant_format=QuantFormat.QDQ, per_channel=True,
                    activation_type=QuantType.QInt8, weight_type=QuantType.QInt8)
    test = np.load(t.DATA / "test.npz")
    sess = ort.InferenceSession(q, providers=["CPUExecutionProvider"])
    pred = np.array([sess.run(None, {"image": t.scale_input(torch.from_numpy(i[None, None])).numpy()})[0]
                     .argmax() for i in test["x"]])
    y = test["y"]
    print(f"onnx int8 desktop: accuracy {np.mean(pred == y):.4f} person_found {pred[y == 1].mean():.4f} "
          f"false_alarm {pred[y == 0].mean():.4f}")


if __name__ == "__main__":
    main()

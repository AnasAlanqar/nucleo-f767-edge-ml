#!/usr/bin/env python3
"""personnet.pt -> int8 ExecuTorch program for the Cortex-M backend.

Calibrates on training images only, then scores the quantized model on test.npz.
"""
import sys

import numpy as np
import torch
from executorch.backends.cortex_m.edge_compile_config import cortex_m_edge_compile_config
from executorch.backends.cortex_m.passes.cortex_m_pass_manager import CortexMPassManager
from executorch.backends.cortex_m.quantizer.quantizer import CortexMQuantizer
from executorch.backends.cortex_m.target_config import CortexM, CortexMTargetConfig
from executorch.exir import ExecutorchBackendConfig, to_edge
from torchao.quantization.pt2e.quantize_pt2e import convert_pt2e, prepare_pt2e

import train as t


class ConvHead(torch.nn.Module):
    """Same math as PersonNet with the linear head as a 1x1 conv, so no reshape
    op (which would pull in the portable kernel library) is needed."""
    def __init__(self, net):
        super().__init__()
        self.features = net.features
        self.head = torch.nn.Conv2d(net.head.in_features, 2, 1)
        self.head.weight.data = net.head.weight.data[:, :, None, None].clone()
        self.head.bias.data = net.head.bias.data.clone()

    def forward(self, x):
        return self.head(torch.nn.functional.avg_pool2d(self.features(x), 3))


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else "personnet"
    ckpt = torch.load(t.DATA / f"{name}.pt", map_location="cpu")
    model = t.PersonNet(ckpt["width"]).eval()
    model.load_state_dict(ckpt["state"])
    model = ConvHead(model).eval()
    example = (torch.zeros(1, 1, 96, 96).to(memory_format=torch.channels_last),)
    prepared = prepare_pt2e(torch.export.export(model, example).module(), CortexMQuantizer())

    def batch(img):
        return t.scale_input(torch.from_numpy(img[None, None])).to(memory_format=torch.channels_last)

    for img in np.load(t.DATA / "train.npz")["x"][5000:6000]:
        prepared(batch(img))
    quantized = convert_pt2e(prepared)

    test = np.load(t.DATA / "test.npz")
    with torch.no_grad():
        pred = np.array([int(quantized(batch(img)).argmax()) for img in test["x"]])
    y = test["y"]
    print(f"int8 desktop: accuracy {np.mean(pred == y):.4f} person_found {pred[y == 1].mean():.4f} "
          f"false_alarm {pred[y == 0].mean():.4f}", flush=True)
    np.save(t.DATA / f"{name}_int8_desktop_pred.npy", pred)

    edge = to_edge(torch.export.export(quantized, example), compile_config=cortex_m_edge_compile_config())
    # Without the target the scratch buffers are sized for another core and the
    # M7 kernels reject them at run time.
    program = CortexMPassManager(edge.exported_program(),
                                 target_config=CortexMTargetConfig(CortexM.M7)).transform()
    edge._edge_programs["forward"] = program
    ops = {}
    for node in program.graph.nodes:
        if node.op == "call_function":
            ops[str(node.target)] = ops.get(str(node.target), 0) + 1
    for op, count in sorted(ops.items()):
        print(count, op)
    buf = edge.to_executorch(config=ExecutorchBackendConfig(extract_delegate_segments=False)).buffer
    (t.DATA / f"{name}.pte").write_bytes(buf)
    print("pte bytes", len(buf))


if __name__ == "__main__":
    main()

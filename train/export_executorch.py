#!/usr/bin/env python3
"""personnet.pt -> int8 ExecuTorch program for the Cortex-M backend.

Calibrates on training images only, then scores the quantized model on test.npz.
"""
import numpy as np
import torch
from executorch.backends.cortex_m.edge_compile_config import cortex_m_edge_compile_config
from executorch.backends.cortex_m.passes.cortex_m_pass_manager import CortexMPassManager
from executorch.backends.cortex_m.quantizer.quantizer import CortexMQuantizer
from executorch.exir import ExecutorchBackendConfig, to_edge
from torchao.quantization.pt2e.quantize_pt2e import convert_pt2e, prepare_pt2e

import train as t


def main():
    ckpt = torch.load(t.DATA / "personnet.pt", map_location="cpu")
    model = t.PersonNet(ckpt["width"]).eval()
    model.load_state_dict(ckpt["state"])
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
    np.save(t.DATA / "int8_desktop_pred.npy", pred)

    edge = to_edge(torch.export.export(quantized, example), compile_config=cortex_m_edge_compile_config())
    program = CortexMPassManager(edge.exported_program()).transform()
    edge._edge_programs["forward"] = program
    ops = {}
    for node in program.graph.nodes:
        if node.op == "call_function":
            ops[str(node.target)] = ops.get(str(node.target), 0) + 1
    for name, count in sorted(ops.items()):
        print(count, name)
    buf = edge.to_executorch(config=ExecutorchBackendConfig(extract_delegate_segments=False)).buffer
    (t.DATA / "personnet.pte").write_bytes(buf)
    print("pte bytes", len(buf))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Train a small int8-friendly person / no-person CNN on 96x96 grayscale.

Inverted-residual network using only ops the Cortex-M kernels cover (conv,
depthwise conv, add, ReLU, average pool, linear). Validation images are held
out of the training set; test.npz is never read here.
"""
import argparse
import csv
import math
import pathlib
import time

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

DATA = pathlib.Path.home() / "nucleo-ml-data"


def conv(i, o, k, s=1, groups=1, act=True):
    layers = [nn.Conv2d(i, o, k, s, k // 2, groups=groups, bias=False), nn.BatchNorm2d(o)]
    return nn.Sequential(*layers, *([nn.ReLU6()] if act else []))


class Block(nn.Module):
    def __init__(self, i, o, stride, expand):
        super().__init__()
        m = i * expand
        self.body = nn.Sequential(conv(i, m, 1), conv(m, m, 3, stride, groups=m),
                                  conv(m, o, 1, act=False))
        self.residual = stride == 1 and i == o

    def forward(self, x):
        return x + self.body(x) if self.residual else self.body(x)


class PersonNet(nn.Module):
    def __init__(self, width=1.0):
        super().__init__()
        c = lambda v: max(8, int(v * width + 4) // 8 * 8)
        layers, i = [conv(1, c(8), 3, 2)], c(8)
        # (expand, channels, repeats, stride)
        for t, o, n, s in [(1, 8, 1, 1), (4, 16, 2, 2), (4, 24, 3, 2), (4, 48, 3, 2), (4, 80, 2, 2)]:
            for k in range(n):
                layers.append(Block(i, c(o), s if k == 0 else 1, t))
                i = c(o)
        layers.append(conv(i, c(192), 1))
        self.features = nn.Sequential(*layers)
        self.head = nn.Linear(c(192), 2)

    def forward(self, x):                   # x: (N, 1, 96, 96), scaled to [-1, 1]
        return self.head(torch.flatten(F.avg_pool2d(self.features(x), 3), 1))


def augment(x):
    """Random flip, scale, shift, brightness and contrast, on the GPU."""
    n, dev = x.shape[0], x.device
    scale = 1 + (torch.rand(n, device=dev) - 0.5) * 0.4
    theta = torch.zeros(n, 2, 3, device=dev)
    theta[:, 0, 0] = scale * (torch.randint(0, 2, (n,), device=dev) * 2 - 1)
    theta[:, 1, 1] = scale
    theta[:, :, 2] = (torch.rand(n, 2, device=dev) - 0.5) * 0.25
    grid = F.affine_grid(theta, x.shape, align_corners=False)
    x = F.grid_sample(x, grid, padding_mode="reflection", align_corners=False)
    gain = 1 + (torch.rand(n, 1, 1, 1, device=dev) - 0.5) * 0.5
    bias = (torch.rand(n, 1, 1, 1, device=dev) - 0.5) * 0.4
    return (x * gain + bias).clamp(-1, 1)


def scale_input(x):
    return (x.float() - 128) / 128


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--epochs", type=int, default=100)
    ap.add_argument("--batch", type=int, default=256)
    ap.add_argument("--lr", type=float, default=0.2)
    ap.add_argument("--width", type=float, default=1.0)
    ap.add_argument("--out", default=str(DATA / "personnet.pt"))
    args = ap.parse_args()
    torch.manual_seed(0)
    dev = "cuda"
    d = np.load(DATA / "train.npz")
    x = torch.from_numpy(d["x"]).unsqueeze(1).to(dev)
    y = torch.from_numpy(d["y"]).long().to(dev)
    n_val = 5000
    vx, vy, x, y = x[:n_val], y[:n_val], x[n_val:], y[n_val:]
    model = PersonNet(args.width).to(dev)
    print("parameters", sum(p.numel() for p in model.parameters()), "train", len(y), flush=True)
    opt = torch.optim.SGD(model.parameters(), args.lr, momentum=0.9, weight_decay=4e-5, nesterov=True)
    steps = len(y) // args.batch
    warm = 3 * steps
    total = args.epochs * steps
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: s / warm if s < warm else
                                              0.5 * (1 + math.cos(math.pi * (s - warm) / max(1, total - warm))))
    best, log = 0.0, []
    for epoch in range(args.epochs):
        t0 = time.time()
        model.train()
        order = torch.randperm(len(y), device=dev)
        for i in range(steps):
            b = order[i * args.batch:(i + 1) * args.batch]
            with torch.autocast("cuda", torch.bfloat16):
                loss = F.cross_entropy(model(augment(scale_input(x[b]))), y[b], label_smoothing=0.05)
            opt.zero_grad(set_to_none=True)
            loss.backward()
            opt.step()
            sched.step()
        model.eval()
        with torch.no_grad():
            pred = torch.cat([model(scale_input(vx[i:i + 512])).argmax(1) for i in range(0, n_val, 512)])
        acc = (pred == vy).float().mean().item()
        log.append([epoch, round(loss.item(), 4), round(acc, 4)])
        if acc > best:
            best = acc
            torch.save({"width": args.width, "state": model.state_dict()}, args.out)
        print(f"epoch {epoch} loss {loss.item():.3f} val {acc:.4f} best {best:.4f} {time.time() - t0:.0f}s",
              flush=True)
    with open(pathlib.Path(args.out).with_suffix(".log.csv"), "w", newline="") as f:
        csv.writer(f).writerows([["epoch", "last_batch_loss", "val_accuracy"], *log])


if __name__ == "__main__":
    main()

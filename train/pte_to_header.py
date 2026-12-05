#!/usr/bin/env python3
"""Write a .pte file as a C array."""
import pathlib
import sys

data = pathlib.Path(sys.argv[1]).read_bytes()
body = ",\n".join(",".join(str(b) for b in data[i:i + 32]) for i in range(0, len(data), 32))
pathlib.Path(sys.argv[2]).write_text(
    f"alignas(16) static const unsigned char personnet_pte[{len(data)}] = {{\n{body}\n}};\n")

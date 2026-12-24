# Copyright 2026 PartialLaugh - https://github.com/NoPaycheque/SC-DataLink
# SPDX-License-Identifier: Apache-2.0   (see LICENSE and NOTICE)
"""Refresh app/sctelemetry/ from CIG's official Star Citizen SDK. Run once per game patch that changes the schema:

    .venv\\Scripts\\python.exe -m pip install grpcio-tools          (build-time only, not shipped)
    .venv\\Scripts\\python.exe tools\\update_telemetry_proto.py <unpacked SDK folder>

The SDK is https://github.com/cig-oss/starcitizen-sdk/releases (starcitizen-sdk-sc-<version>.zip). This copies its
two .proto files and its LICENSE (the Star Citizen Developer Terms and Licence, which covers them) into
app/sctelemetry/, and generates the Python message classes (api_pb2.py, types_pb2.py) next to them. The only change
to CIG's generated code: api_pb2.py imports types_pb2 relatively, so the package works inside the exe.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "sctelemetry"
REL = Path("sc") / "game" / "telemetry" / "v1"


def main(sdk: Path) -> int:
    proto_root = sdk / "crates" / "sc-telemetry-proto" / "proto"
    if not (proto_root / REL / "api.proto").is_file():
        print(f"no {REL / 'api.proto'} under {proto_root}")
        return 1
    from grpc_tools import protoc  # noqa: PLC0415 - build-time only
    (OUT / "proto" / REL).mkdir(parents=True, exist_ok=True)
    for name in ("api.proto", "types.proto"):
        shutil.copyfile(proto_root / REL / name, OUT / "proto" / REL / name)
    shutil.copyfile(sdk / "LICENSE", OUT / "LICENSE")
    shutil.copyfile(sdk / "NOTICE", OUT / "NOTICE")             # "Include this licence and required notices"
    shutil.copyfile(sdk / "SDK_VERSION.md", OUT / "SDK_VERSION.md")
    tmp = OUT / "_gen"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    args = ["protoc", f"-I{OUT / 'proto'}", f"--python_out={tmp}"] + \
        [str(OUT / "proto" / REL / n) for n in ("api.proto", "types.proto")]
    if protoc.main(args) != 0:
        print("protoc failed")
        return 1
    for name in ("api_pb2.py", "types_pb2.py"):
        src = (tmp / REL / name).read_text(encoding="utf-8")
        src = re.sub(r"^from sc\.game\.telemetry\.v1 import types_pb2 as (\w+)$", r"from . import types_pb2 as \1",
                     src, flags=re.M)
        (OUT / name).write_text(src, encoding="utf-8", newline="\n")
    shutil.rmtree(tmp)
    print(f"updated {OUT}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1])))

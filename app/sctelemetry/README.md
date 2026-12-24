# Star Citizen telemetry schema (from CIG's SDK)

The files in this folder come from Cloud Imperium Games' official **Star Citizen SDK**
(https://github.com/cig-oss/starcitizen-sdk, release `sc-5.0.4`, telemetry schema `sc.game.telemetry.v1`, see
`SDK_VERSION.md`). They are **not** under SC DataLink's Apache-2.0 licence: they are covered by the
**Star Citizen Developer Terms and Licence** in `LICENSE` in this folder. Copyright Cloud Imperium Games.

| File | What it is | Changes |
|---|---|---|
| `proto/sc/game/telemetry/v1/api.proto`, `types.proto` | CIG's schema | none (copied as is) |
| `api_pb2.py`, `types_pb2.py` | Python classes generated from the schema with `protoc` (grpcio-tools) | `api_pb2.py` imports `types_pb2` relatively (`from . import types_pb2`), so the package works inside the app |
| `LICENSE`, `NOTICE`, `SDK_VERSION.md` | from the SDK | none |

Refresh with `tools/update_telemetry_proto.py <unpacked SDK folder>` when a game patch changes the schema.

SC DataLink is an unofficial, third-party community project. It is not made by, affiliated with, endorsed or supported
by Roberts Space Industries or Cloud Imperium Games. How SC DataLink follows these terms: `docs/telemetry.md` and
`docs/terms-of-service.md`.

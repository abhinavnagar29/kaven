"""The phone's way in when it is on the same Wi-Fi or hotspot as the laptop. The phone itself needs no internet.

TRAVO keeps listening on this machine only. This is a second, encrypted door on port 8443 that passes
connections on to it. Everything behind it needs TRAVO's password (api/main.py: enforce_login).

    phone_door.py make NAME...     certificates for these names and addresses
    phone_door.py serve [PORT]     open the door
"""
from __future__ import annotations

import asyncio
import os
import ssl
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from core.tls import generate_private_authority  # noqa: E402

FOLDER = Path(os.environ.get("TRAVO_HOME", Path.home() / ".local/share/travo")) / "phone"
MOST = 64  # connections at once


def make(names: list[str]) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, data in zip(("authority.crt", "server.crt", "server.key"), generate_private_authority(names)):
        path = FOLDER / name
        path.unlink(missing_ok=True)
        with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "wb") as f:
            f.write(data)


async def serve(inner: int, outer: int = 8443) -> None:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(FOLDER / "server.crt", FOLDER / "server.key")
    room = asyncio.Semaphore(MOST)

    async def copy(source: asyncio.StreamReader, to: asyncio.StreamWriter) -> None:
        while data := await source.read(65536):
            to.write(data)
            await to.drain()

    async def visitor(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if room.locked():
            return writer.close()
        async with room:
            to = None
            try:
                back, to = await asyncio.open_connection("127.0.0.1", inner)
                ways = [asyncio.create_task(copy(reader, to)), asyncio.create_task(copy(back, writer))]
                _, open_ways = await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
                for way in open_ways:
                    way.cancel()
                await asyncio.gather(*ways, return_exceptions=True)
            except OSError:
                pass
            finally:
                for end in (writer, to):
                    if end:
                        end.close()

    server = await asyncio.start_server(visitor, "0.0.0.0", outer, ssl=context, ssl_handshake_timeout=10)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    if sys.argv[1] == "make":
        make(sys.argv[2:])
    else:
        asyncio.run(serve(int(sys.argv[2]) if len(sys.argv) > 2 else 8000))

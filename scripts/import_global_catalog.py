#!/usr/bin/env python3
"""Download and import the attributed global vehicle engine CSV into FAIR VALUE.

Required environment:
  FAIR_VALUE_BASE_URL=https://your-fair-value-service.onrender.com
  FAIR_VALUE_ADMIN_KEY=<admin key>

Run:
  python scripts/import_global_catalog.py
"""
from __future__ import annotations

import os
import sys
import uuid
import urllib.request
import urllib.error

SOURCE_URL = "https://raw.githubusercontent.com/gor3a/vehicle-makes-models/main/data/csv/engines.csv"
SOURCE_PAGE = "https://github.com/gor3a/vehicle-makes-models/blob/main/data/csv/engines.csv"
LICENSE = "ODbL 1.0 — attribution vehicle-makes-models and autoevolution.com; adapted database shared under ODbL 1.0"
SOURCE_NAME = "vehicle-makes-models / autoevolution"


def main() -> int:
    base = os.environ.get("FAIR_VALUE_BASE_URL", "").rstrip("/")
    admin_key = os.environ.get("FAIR_VALUE_ADMIN_KEY", "")
    if not base or not admin_key:
        print("Définissez FAIR_VALUE_BASE_URL et FAIR_VALUE_ADMIN_KEY.", file=sys.stderr)
        return 2

    print("Téléchargement du référentiel CSV…")
    request = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "FAIR-VALUE-catalog-import/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            content = response.read(100 * 1024 * 1024 + 1)
    except Exception as exc:
        print(f"Téléchargement impossible : {exc}", file=sys.stderr)
        return 1
    if len(content) > 100 * 1024 * 1024:
        print("Le CSV dépasse la limite d'import de 100 Mo.", file=sys.stderr)
        return 1

    boundary = "----FairValue" + uuid.uuid4().hex
    fields = {
        "source_url": SOURCE_PAGE,
        "data_license": LICENSE,
        "source_name": SOURCE_NAME,
    }
    chunks = []
    for name, value in fields.items():
        chunks.extend([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode(),
            value.encode("utf-8") + b"\r\n",
        ])
    chunks.extend([
        f"--{boundary}\r\n".encode(),
        b'Content-Disposition: form-data; name="file"; filename="engines.csv"\r\n',
        b"Content-Type: text/csv\r\n\r\n",
        content,
        b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ])
    payload = b"".join(chunks)
    endpoint = base + "/api/admin/catalog/import-hierarchy"
    req = urllib.request.Request(
        endpoint,
        data=payload,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Content-Length": str(len(payload)),
            "X-Admin-Key": admin_key,
            "User-Agent": "FAIR-VALUE-catalog-import/1.0",
        },
        method="POST",
    )
    print("Envoi du catalogue à FAIR VALUE…")
    try:
        with urllib.request.urlopen(req, timeout=240) as response:
            result = response.read().decode("utf-8", errors="replace")
            print(result)
            return 0
    except urllib.error.HTTPError as exc:
        print(f"Import refusé ({exc.code}) : {exc.read().decode('utf-8', errors='replace')}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Import impossible : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

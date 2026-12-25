"""Resume a good pair and reject damage or a changed build without touching it."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import sys

from runner import run


def fingerprint(directory):
    return {p.name:sha256(p.read_bytes()).digest() for p in directory.iterdir()}


if __name__=="__main__":
    source=Path(sys.argv[1])
    wheels=sys.argv[2:4]
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        for p in source.glob("0-*.json"):
            shutil.copy(p,folder)
        target=folder/"0-1-1.json"
        original=target.read_bytes()
        initial=fingerprint(folder)
        run(folder,wheels,1)
        assert fingerprint(folder)==initial
        for key in ("key","sha"):
            row=json.loads(original)
            row[key]="0"*64
            target.write_text(json.dumps(row))
            before=fingerprint(folder)
            try:
                run(folder,wheels,1)
            except ValueError as error:
                print(str(error))
            else:
                raise AssertionError(key)
            assert fingerprint(folder)==before
            target.write_bytes(original)
        assert fingerprint(folder)==initial

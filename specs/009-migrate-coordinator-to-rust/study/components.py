"""Alternate installed interpreters, keeping import and setup out of reply costs."""
from pathlib import Path
import argparse
import json
import os
import subprocess
import sys
import tempfile


def child(folder, variants):
    from contextlib import redirect_stdout
    from io import StringIO
    import replay
    from oeis_learn import publication
    validate = publication._validate
    for case, size, group, mode in variants:
        if mode=="python":
            publication._validate=lambda batch,snapshot,epoch,live:validate(batch,snapshot,epoch,False)
        else:
            publication._validate=validate
        text=StringIO()
        with redirect_stdout(text):
            replay.replay(folder/(case+str(size)), case,mode,size=size,group=group)
        print(text.getvalue().rstrip(),flush=True)


def run(args):
    control=[["small",256,1,"sample"],["tail",64,8,"sample"],["tail",512,8,"sample"]]
    fixtures=[[case,256,8,"sample"] for case in ("wide","small","tail")]
    diagnostic=[[case,256,8,"off"] for case in ("wide","small","tail")]
    work=fixtures+control
    env=dict(os.environ, PYTHONPATH=str(Path("tests").resolve()))
    args.output.mkdir(exist_ok=True)
    if args.oracle:
        for arm in (0,1):
            subset=[[*row[:3],"oracle" if arm==1 else "check"] for row in fixtures]
            with (args.output/f"check-{arm}.log").open("w") as out:
                subprocess.run([args.python[arm],__file__,"child",args.folder,json.dumps(subset)],
                               env=env,stdout=out,check=True)
        return
    for i in range(args.n):
        for pos in range(2):
            arm=(i+pos)%2
            target=args.output/f"{i}-{pos}-{arm}.json"
            if target.exists():
                continue
            variants=work+diagnostic
            if arm==1:
                variants=variants+[[*row[:3],"python"] for row in fixtures]
            if i%2:
                variants=list(reversed(variants))
            with tempfile.TemporaryDirectory() as d:
                raw=subprocess.check_output([args.python[arm],__file__,"child",args.folder,json.dumps(variants)],
                      env=dict(env,TMPDIR=d,XDG_CACHE_HOME=d),text=True)
            results=[json.loads(line) for line in raw.splitlines()]
            assert len(results)==len(variants)
            target.with_suffix(".partial").write_text(json.dumps(results))
            target.with_suffix(".partial").replace(target)
            print(target.name,flush=True)


if __name__=="__main__":
    if sys.argv[1]=="child":
        child(Path(sys.argv[2]),json.loads(sys.argv[3]))
    else:
        p=argparse.ArgumentParser()
        p.add_argument("folder",type=Path)
        p.add_argument("output",type=Path)
        p.add_argument("python",nargs=2)
        p.add_argument("--oracle",action="store_true")
        p.add_argument("--n",type=int,default=6)
        run(p.parse_args())

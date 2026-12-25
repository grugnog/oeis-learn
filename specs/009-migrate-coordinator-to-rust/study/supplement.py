"""Keep aggregate component and feedback data, never receipts or training examples."""
import json
import math
from pathlib import Path
from statistics import median
import sys


def reduce(folder):
    groups = {name: {} for name in ("workers","learning","feedback")}
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_text())
        if path.stem.startswith(("history","learn")):
            group = "learning"
        elif path.stem.startswith(("wire","schedule","slice","stop-")):
            group = "workers"
        else:
            group = "feedback"
            stamps = sorted(data.pop("latency_ns", []))
            if stamps:
                assert len(stamps)==data["measured"]["replies"] and min(stamps)>=0
                data["completion_to_commit_ns"] = dict(
                    median=median(stamps), p95=stamps[math.ceil(.95*len(stamps))-1], count=len(stamps))
            data.pop("roots",None)
            data.pop("samples",None)
            data.pop("phases",None)
            # Missing new-verdict counters in old installations are not zero.
            if data.get("measured") and not data["measured"]["new_verdicts"] and data["resolved"]:
                data["measured"]["new_eligible"]=data["measured"]["new_verdicts"]=None
        groups[group][path.stem] = data
    for name, group in groups.items():
        if group:
            text = json.dumps(group,sort_keys=True,indent=2,allow_nan=False)
            assert not any(k in text for k in ("/home/", "/workspace/", "A0000", "structure", "held_out"))
            (folder.parent/(name+".json")).write_text(text+"\n")
    workers = groups["workers"]
    for family in ("schedule","wire","slice","stop-"):
        variants = sorted({row.get("variant",row.get("policy")) for key,row in workers.items() if key.startswith(family)})
        for variant in variants:
            group = [r for key,r in workers.items() if key.startswith(family) and r.get("variant",r.get("policy"))==variant]
            series = [dict(r.get("stats",r.get("results",{})),**r.get("sender",{})) for r in group]
            print(family,variant,len(group),{k:round(median(r[k] for r in series)/1e6,2)
                for k in series[0] if k.endswith(("_cpu_ns","drain_ns","interval_wall_ns","short_ns","longest_gap_ns"))})
    for key,data in groups["feedback"].items():
        print(key, *(round(data[k],3) for k in ("wall","cpu","restore")),data["resolved"],data.get("cohort",{}).get("served"),
              data.get("completion_to_commit_ns",""),data.get("fits",{}))


if __name__=="__main__":
    reduce(Path(sys.argv[1]))

"""Optional study components. W points at the private root with ref and cand wheels.
Keep scratch inputs in separate subdirectories. Use a new W if a wheel changes.
Run workers learn diag1 before more diag2 policy. Only aggregate observations leave W.
"""
from pathlib import Path
import os,sys,tempfile,subprocess,json
w=Path(os.environ['W'])
d=next(Path('specs').glob("009-*/study")).resolve()
a,b=[str(w/x/"env/bin/python") for x in ['ref','cand']]
out=w/'extras'
out.mkdir(exist_ok=True)
env=dict(os.environ,PYTHONPATH=os.pathsep.join([os.getcwd()+'/tests',str(d),os.getcwd()]),PYTHONWARNINGS='ignore:Failed to initialize NumPy')
env.pop('LD_LIBRARY_PATH',None)
def trial(name,py,script,*args):
    p=out/(name+'.json')
    if p.exists(): return
    with tempfile.TemporaryDirectory() as tmp:
        opts=[str(x).replace('@',tmp+'/run') for x in args]
        r=subprocess.run([py,str(d/(script+'.py')),*opts],env=dict(env,TMPDIR=tmp,XDG_CACHE_HOME=tmp),capture_output=True,text=True)
    if r.returncode:
        print(name,r.stderr[-780:],r.stdout[-120:],flush=True)
        (out/(name+'.err')).write_text(r.stderr)
    else:
        p.write_text(json.dumps(json.loads(r.stdout.splitlines()[-1])))
        print(name,'ok',flush=True)
if 'workers' in sys.argv:
    for i in range(2):
        trial('schedule'+str(i),b,'worker_trials','@','schedule',i)
        for case in ('012' if i==0 else '210'):
            trial('wire'+str(i)+'-'+case,b,'worker_trials','@','wire',case)
    for i in range(2):
        for case in ['64','256','512','adaptive'][::1-2*i]:
            trial('slice'+str(i)+'-'+case,b,'slice_trials','@',case)
    for case in ('adaptive','256'):
        trial('stop-'+case,b,'slice_trials','@',case,'--interrupt')
if 'learn' in sys.argv:
    with tempfile.TemporaryDirectory() as tmp:
        r=Path(tmp)/'events'
        trial('learna',a,'learner_replay',r,'--observe')
        trial('learnb',b,'learner_replay','@','--observe','--expect',r/'events.json')
    for i in range(2):
        trial('history'+str(i),b,'history_cost','@','--steps',512,*(['--grouped-first'] if i else []))
for arg in sys.argv:
    if arg.startswith("diag"):
        n=int(arg[4:])
        modes=dict(plain=['--measure'],detail=['--measure','--detail'],live=['--live'])
        if n>1:
            modes.pop('live')
            modes.update(serial=['--serial'],wrapped=['--wire','0'])
        for i in range(n):
            for mode,args in list(modes.items())[::1-2*(i%2)]:
                for arm,py in [('r',a),('b',b)][::1-2*(i%2)]:
                    if not (arm=='r' and mode in ('serial','wrapped')):
                        trial(f'{mode}{i}{arm}',py,'diagnostics',*args)
if 'more' in sys.argv:
    for i in range(2,6):
        for case in ('102' if i==2 else '201' if i==3 else '021' if i==4 else '120'):
            trial('wire'+str(i)+'-'+case,b,'worker_trials','@','wire',case)
        if i>=4: continue
        for case in ('256','512','adaptive')[::1-2*(i%2)]:
            trial('slice'+str(i)+'-'+case,b,'slice_trials','@',case)
if 'policy' in sys.argv:
    for i in range(2):
        for tag,py,params in [('fixedb',b,[]),('adaptive',b,['--slice','adaptive']),
                           ('larger',a,['--slice','512']),('largeb',b,['--slice','512'])][::1-2*i]:
            trial(tag+str(i), py,'diagnostics',*params)

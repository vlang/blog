"""Measure historical V builds and Option records on macOS.

The protocol matches the published October 5, 2026 measurements. Machine and
toolchain descriptions in metadata describe the original run; update them for
a different host before reproducing the experiment.
"""

from pathlib import Path
import hashlib
import json
import os
import re
import statistics
import subprocess
base=Path(__file__).resolve().parent
all_refs=json.loads((base/'checkpoints.json').read_text())
names=['interface-before','interface-after','option-before','option-after']
refs={name:all_refs[name] for name in names}
env=os.environ.copy()
for key in ['VEXE','VFLAGS','VOSARGS','VROOT']:env.pop(key,None)
env['V_MACOS_V3_NO_FALLBACK']='1'
env['V_C_ERROR_BUG_REPORT_DISABLED']='1'
flags=['-no-parallel','-nocache','-gc','none','-prealloc','-cc','tcc']
versions={}
hashes={}
layouts={}
for name in names:
    wd=base/name
    actual=subprocess.check_output(['git','rev-parse','HEAD'],cwd=wd,text=True).strip()
    if actual!=refs[name]:raise RuntimeError('Unexpected checkout: '+name)
    subprocess.run(['git','diff','--quiet'],cwd=wd,check=True)
    versions[name]=subprocess.check_output(['./v','version'],cwd=wd,env=env,text=True).strip()
    hashes[name]=hashlib.sha256((wd/'v').read_bytes()).hexdigest()
    subprocess.run(['./v',*flags,'-o','layout',str(base/'layout.v')],cwd=wd,env=env,check=True)
    output=subprocess.check_output(['./layout'],cwd=wd,env=env,text=True)
    layouts[name]={k:int(v) for k,v in [line.split('=') for line in output.splitlines()]}
    print(name+' '+json.dumps(layouts[name]),flush=True)
rows=[]
for iteration in range(4):
    order=names if iteration%2==0 else list(reversed(names))
    for name in order:
        wd=base/name
        log=base/(name+'-full-'+str(iteration)+'.time')
        stdout=base/(name+'-full-'+str(iteration)+'.log')
        command=['/usr/bin/time','-l','-o',str(log),'./v',*flags,'-o','bench-output','cmd/v']
        with stdout.open('w') as out:
            result=subprocess.run(command,cwd=wd,env=env,stdout=out,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError(name+': '+stdout.read_text()[-3000:])
        report=log.read_text()
        peak=int(re.search(r'(\d+)\s+maximum resident set size',report).group(1))
        elapsed=float(re.search(r'([\d.]+)\s+real',report).group(1))
        version=subprocess.check_output(['./bench-output','version'],cwd=wd,env=env,text=True).strip()
        row={'checkpoint':name,'commit':refs[name],'workload':'full_build','iteration':iteration,'peak_rss_bytes':peak,'elapsed_seconds':elapsed,'built_compiler_version':version}
        print(json.dumps(row),flush=True)
        if iteration:
            rows.append(row)
            (base/'results-runs.json').write_text(json.dumps(rows,indent=2)+'\n')
record_rows=[]
for name in ['option-before','option-after']:
    wd=base/name
    subprocess.run(['./v','-no-parallel','-nocache','-gc','none','-cc','clang','-cflags','-O1','-o','option-records',str(base/'option_records.v')],cwd=wd,env=env,check=True)
for iteration in range(4):
    order=['option-before','option-after'] if iteration%2==0 else ['option-after','option-before']
    for name in order:
        log=base/(name+'-records-'+str(iteration)+'.time')
        output=subprocess.check_output(['/usr/bin/time','-l','-o',str(log),'./option-records'],cwd=base/name,env=env,text=True).strip()
        peak=int(re.search(r'(\d+)\s+maximum resident set size',log.read_text()).group(1))
        row={'checkpoint':name,'iteration':iteration,'peak_rss_bytes':peak,'output':output}
        print('records '+json.dumps(row),flush=True)
        if iteration:record_rows.append(row)
(base/'record-runs.json').write_text(json.dumps(record_rows,indent=2)+'\n')
def stats(values):return {'median_peak_rss_bytes':statistics.median(values),'min_peak_rss_bytes':min(values),'max_peak_rss_bytes':max(values),'runs':len(values)}
def compare(before,after,values):
    data={'before':stats(values(before)),'after':stats(values(after))}
    data['saved_bytes']=data['before']['median_peak_rss_bytes']-data['after']['median_peak_rss_bytes']
    data['saved_percent']=100*data['saved_bytes']/data['before']['median_peak_rss_bytes']
    return data
rss=lambda name:[r['peak_rss_bytes'] for r in rows if r['checkpoint']==name]
record_rss=lambda name:[r['peak_rss_bytes'] for r in record_rows if r['checkpoint']==name]
summary={'interface':compare('interface-before','interface-after',rss),'option':compare('option-before','option-after',rss),'period_overall':compare('interface-before','option-after',rss),'option_records':compare('option-before','option-after',record_rss)}
metadata={'date':'2026-10-05','cpu':'Apple M5 Max','architecture':'arm64','ram_bytes':137438953472,'os':'macOS 26.5 (25F71)','c_compiler':'Bundled TinyCC 0.9.28rc 2026-07-24 HEAD@85ba3ae8 (AArch64 Darwin); identical artifacts in every checkout','option_record_c_compiler':'Apple Clang 21.0.0 (clang-2100.1.1.101)','compiler_build_flags':flags,'workload_flags':flags,'measurement':'/usr/bin/time -l; maximum resident set size in bytes','protocol':'One unrecorded warm-up per checkpoint, then three serial measured full builds per checkpoint. The order of the four checkpoints reverses each iteration. The host also runs unrelated background work. Times are retained for audit, without speed claims.','checkpoints':refs,'compiler_versions':versions,'compiler_sha256':hashes,'layouts_bytes':layouts,'map_measurement_limitation':'The exact immediate post-map V3 snapshot d4d4aff675 could not self-build with this setup: bootstrap fallback required a missing vc/v.c. No compiler RSS reduction is attributed to the map change alone. Its layout was independently probed as 8 bytes; its parent layout was 144 bytes.','period_comparison_note':'The period_overall result compares different source trees from September 9 and September 30. It includes other compiler changes, such as arena page reclamation and the removal of the V1 compatibility compiler. It does not isolate these three layout changes.'}
result={'metadata':metadata,'summary':summary,'runs':rows,'option_record_runs':record_rows}
(base/'results.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(summary,indent=2),flush=True)

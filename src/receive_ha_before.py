"""Receive HA BEFORE and complete the existing BEFORE without rechecking old members."""
import json
from datetime import datetime,timezone
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'src'))
import yaml
from day22_before import intake,SCOPES,names,dump,csv_dump,official_check,verify_hai,payload
from merge_cvat import manifest_by_name,audit_xml,build_merge,preflight_output,write_new_or_identical,sha256
from compare_independent import compare_boxes


def main():
    original=verify_hai();inbox=ROOT/'work/inbox/before'
    previous=json.loads((ROOT/'reports/before_intake/latest.json').read_text(encoding='utf-8'))
    oldchecks=json.loads((ROOT/previous['run']/'member-checks.json').read_text(encoding='utf-8'))
    run=ROOT/'reports/before_intake'/('ha-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));run.mkdir(parents=True)
    downloads=Path.home()/'Downloads'
    variants=[p for p in downloads.glob('*.xml') if p.stem.casefold().startswith('ha_oms_before')]
    if len(variants)!=1 or variants[0].name!='HA_oms_before.xml':raise ValueError('HA BEFORE missing or ambiguous: '+str([p.name for p in variants]))
    receipts=intake(downloads,inbox);dump(run/'receipt.json',receipts)
    manifest=manifest_by_name(ROOT/'work/images.jsonl');ha=inbox/'HA_oms_before.xml'
    _,audit=audit_xml(ha,'oms',names(range(11,21)),manifest);dump(run/'HA-source-audit.json',audit)
    commands=[];checked=official_check(ha,'HA_oms_before',run,commands);checked.update(member='HA',kind='oms')
    oldchecks=[c for c in oldchecks if c.get('member')!='HA'];dump(run/'member-checks.json',oldchecks+[checked])
    built=[];merge={}
    for kind,scope in [('oms',names(range(1,21))),('pose',names([1,3,4,5,8,9,13,20]))]:
        sources=[(inbox/r['file'],SCOPES[r['file']][2]) for r in receipts if SCOPES[r['file']][1]==kind]
        raw,info=build_merge(sources,kind,manifest,scope)
        target=ROOT/'exports/before'/(kind+'.xml');preflight_output(target,raw,[p for p,_ in sources]);built.append((target,raw,info,sources))
    for target,raw,info,sources in built:
        write_new_or_identical(target,raw,[p for p,_ in sources]);merge[target.stem]=dict(path=str(target.relative_to(ROOT)),sha256=sha256(target),**info)
    merged=official_check(ROOT/'exports/before','MERGED',run,commands)
    threshold=yaml.safe_load((ROOT/'config/thresholds.yaml').read_text(encoding='utf-8'))
    a=payload([ha],manifest);b=payload([ROOT/'work/independent/oms.xml'],manifest)
    name_a={r['image_uid']:r['file_name'] for r in a['images']};name_b={r['image_uid']:r['file_name'] for r in b['images']}
    comparison=[]
    for name in names([11,13,15,17]):
        comparison.extend(compare_boxes([r for r in a['boxes'] if name_a[r['image_uid']]==name],[r for r in b['boxes'] if name_b[r['image_uid']]==name],threshold,name,'HA BEFORE','HAI independent BEFORE'))
    dump(run/'ha-hai-before.json',comparison);csv_dump(run/'ha-hai-before.csv',comparison)
    summary=dict(box_pairs=sum(r['kind']=='matched' for r in comparison),unmatched_boxes=sum(r['kind']!='matched' for r in comparison),
        differences=dict(__import__('collections').Counter(f for r in comparison for f in r['differences'])))
    result=dict(run=str(run.relative_to(ROOT)),all_five_before_received=True,official_before_created=True,missing_file=None,
        missing_oms_images=[],hai_seal=original,merge=merge,merged_checker=merged,ha_checker=checked,ha_hai_summary=summary,
        ha_after_pending=True,inputs_verified_unchanged=True)
    dump(run/'commands.json',commands);dump(run/'status.json',result);dump(ROOT/'reports/before_intake/latest.json',result)
    (run/'SHA256SUMS.txt').write_text(''.join(r['sha256']+'  '+r['file']+'\n' for r in receipts),encoding='utf-8')
    for r in receipts:assert sha256(Path(r['source']))==sha256(ROOT/r['copy'])==r['sha256']
    assert verify_hai()==original
    print(json.dumps(dict(run=result['run'],ha_sha256=sha256(ha),ha_checker=checked,ha_hai_summary=summary),indent=2,ensure_ascii=False))


if __name__=='__main__':main()

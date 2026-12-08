"""Receive AFTER, preserve BEFORE, compare rounds and prepare reviewer evidence."""
import argparse
import csv
import json
import shutil
import sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'src'))
import yaml
from day22_before import SCOPES, HAI_SCOPES, names, verify_hai, dump, csv_dump, official_check, payload
from merge_cvat import audit_xml,build_merge,preflight_output,write_new_or_identical,manifest_by_name,sha256
from round_changes import exact_changes,four_version
from compare_independent import compare_boxes
from round_changes import rows_for


def receive(downloads,inbox):
    receipts=[]
    for before_name in SCOPES:
        name=before_name.replace('_before','_after');target=inbox/name
        candidates=[p for p in downloads.glob('*.xml') if p.stem.casefold().startswith(Path(name).stem.casefold())]
        if not candidates and not target.exists():
            if name.startswith('HA_'):continue
            raise FileNotFoundError(name)
        if candidates:
            versions=[dict(path=str(p),sha256=sha256(p)) for p in candidates]
            if len(candidates)!=1 or candidates[0].name!=name:
                raise ValueError('Explicit version choice required; no input selected: '+json.dumps(versions))
            source=candidates[0];h=sha256(source)
            if target.exists() and sha256(target)!=h:raise FileExistsError('Existing AFTER differs; preserved: '+str(target))
            if not target.exists():
                target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as f:f.write(source.read_bytes())
                shutil.copystat(source,target)
            assert sha256(source)==sha256(target)==h
        else:source=None;h=sha256(target)
        receipts.append(dict(file=name,source=str(source) if source else None,copy=str(target.relative_to(ROOT)),sha256=h,bytes=target.stat().st_size))
    return receipts


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--downloads',type=Path,default=Path.home()/'Downloads');args=p.parse_args()
    original=verify_hai()
    baseline={str(p):sha256(p) for p in [*list((ROOT/'work/inbox/before').glob('*')),
        ROOT/'work/independent/oms.xml',ROOT/'work/independent/pose.xml',ROOT/'work/independent/SHA256SUMS.txt',
        *list((ROOT/'qc').glob('*')),*list((ROOT/'work/visual_qc').rglob('reviews.json'))] if p.is_file()}
    run=ROOT/'reports/rounds'/('after-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));run.mkdir(parents=True)
    receipts=receive(args.downloads,ROOT/'work/inbox/after');dump(run/'after-receipts.json',receipts)
    (run/'SHA256SUMS.txt').write_text(''.join(r['sha256']+'  '+r['file']+'\n' for r in receipts),encoding='utf-8')
    manifest=manifest_by_name(ROOT/'work/images.jsonl');thresholds=yaml.safe_load((ROOT/'config/thresholds.yaml').read_text(encoding='utf-8'))
    paths={};data={};audits=[];changes=[];commands=[];checks=[]
    # BEFORE checker outputs already exist and are keyed by immutable source hashes.
    previous=json.loads((ROOT/'reports/before_intake/latest.json').read_text(encoding='utf-8'))
    old_checks=json.loads((ROOT/previous['run']/'member-checks.json').read_text(encoding='utf-8'))
    members=['DUONG','HUNG','HAI']+(['HA'] if (ROOT/'work/inbox/after/HA_oms_after.xml').exists() else [])
    before_checks=[]
    for member in members:
        kinds=['oms'] if member=='HA' else ['oms','pose']
        paths[member]={};data[member]={}
        for phase in ['before','after']:
            paths[member][phase]={}
            for kind in kinds:
                source=(ROOT/'work/independent'/('after' if phase=='after' else '')/(kind+'.xml')) if member=='HAI' else ROOT/f'work/inbox/{phase}/{member}_{kind}_{phase}.xml'
                scope=HAI_SCOPES[kind] if member=='HAI' else SCOPES[f'{member}_{kind}_before.xml'][2]
                _,audit=audit_xml(source,kind,scope,manifest)
                audit.update(member=member,phase=phase,group_ids=sorted({e.get('group_id') for im in __import__('xml.etree.ElementTree',fromlist=['parse']).parse(source).getroot().findall('image') for e in im.iter() if e.get('group_id') is not None}))
                audits.append(audit);paths[member][phase][kind]=source
            data[member][phase]=payload(list(paths[member][phase].values()),manifest)
        for kind in kinds:
            delta,_=exact_changes(paths[member]['before'][kind],paths[member]['after'][kind],data[member]['before'],data[member]['after'],kind,thresholds,member)
            delta['xml_bytes_identical']=sha256(paths[member]['before'][kind])==sha256(paths[member]['after'][kind])
            changes.append(delta)
        before_staging=ROOT/'work/rounds_inputs'/run.name/(member+'_BEFORE');before_staging.mkdir(parents=True)
        for kind,source in paths[member]['before'].items():
            with (before_staging/(kind+'.xml')).open('xb') as f:f.write(source.read_bytes())
        before_checked=official_check(before_staging,member+'_BEFORE',run,commands);before_checked['member']=member;before_checks.append(before_checked)
        staging=ROOT/'work/rounds_inputs'/run.name/member;staging.mkdir(parents=True)
        for kind,source in paths[member]['after'].items():
            with (staging/(kind+'.xml')).open('xb') as f:f.write(source.read_bytes())
        checked=official_check(staging,member+'_AFTER',run,commands);checked['member']=member;checks.append(checked)
    ha_before=ROOT/'work/inbox/before/HA_oms_before.xml';ha_after=ROOT/'work/inbox/after/HA_oms_after.xml'
    # A HA BEFORE must already be archived and hash-recorded by the existing BEFORE intake.
    ha_preserved=ha_before.exists() and any(s.get('sha256')==sha256(ha_before) for s in previous.get('merge',{}).get('oms',{}).get('sources',[]) if Path(s['source']).name=='HA_oms_before.xml')
    full=ha_preserved and ha_after.exists()
    if full:audit_xml(ha_after,'oms',names(range(11,21)),manifest)
    targets=ROOT/('exports/after' if full else 'work/after_partial')
    merges={};built=[]
    for kind,required in [('oms',names(range(1,21))),('pose',names([1,3,4,5,8,9,13,20]))]:
        sources=[(paths[m]['after'][kind],SCOPES[f'{m}_{kind}_before.xml'][2]) for m in ['DUONG','HUNG']]
        if full and kind=='oms':sources.append((ha_after,names(range(11,21))))
        raw,info=build_merge(sources,kind,manifest,required,partial=not full)
        out=targets/(kind+'.xml');preflight_output(out,raw,[s for s,_ in sources]);built.append((out,raw,info,sources))
    for out,raw,info,sources in built:
        write_new_or_identical(out,raw,[s for s,_ in sources]);merges[out.stem]=dict(path=str(out.relative_to(ROOT)),sha256=sha256(out),**info)
    merge_check=official_check(targets,'PRIMARY_AFTER',run,commands)
    four=four_version(data['HUNG']['before'],data['HUNG']['after'],data['HAI']['before'],data['HAI']['after'],thresholds)
    if ha_preserved:
        four['summary']['before']['oms_waiting_for_ha']=[]
    if full:
        four['summary']['after']['oms_waiting_for_ha']=[]
    if full:
        ha_comparisons={}
        for phase in ['before','after']:
            ha_comparisons[phase]=[row for name in names([11,13,15,17]) for row in compare_boxes(
                rows_for(data['HA'][phase],'oms',name),rows_for(data['HAI'][phase],'oms',name),thresholds,name,'HA '+phase,'HAI independent '+phase)]
            csv_dump(run/('ha-hai-'+phase+'.csv'),ha_comparisons[phase])
        dump(run/'ha-hai-rounds.json',ha_comparisons)
    dump(run/'changes.json',changes);csv_dump(run/'annotation-changes.csv',[r for d in changes for r in d['events']])
    dump(run/'four-versions.json',four);csv_dump(run/'four-keypoints.csv',four['keypoints']);csv_dump(run/'four-box-fields.csv',four['box_fields'])
    dump(run/'source-audits.json',audits);dump(run/'after-checks.json',checks);dump(run/'commands.json',commands)
    dump(run/'before-checks.json',before_checks)
    summary=[]
    for member in members:
        olds=[c for c in before_checks if c['member']==member]
        now=next(c for c in checks if c['member']==member)
        summary.append(dict(member=member,before_ERROR=sum(c.get('n_error',0) for c in olds),before_REVIEW=sum(c.get('n_review',0) for c in olds),
            after_ERROR=now['n_error'],after_REVIEW=now['n_review'],after_boxes=now['n_boxes'],after_poses=now['n_poses']))
    if ha_preserved and 'HA' not in members:
        hc=previous.get('ha_checker',{})
        summary.append(dict(member='HA',before_ERROR=hc.get('n_error'),before_REVIEW=hc.get('n_review'),after_ERROR=None,after_REVIEW=None,after_boxes=None,after_poses=None))
    csv_dump(run/'checker-before-after.csv',summary)
    queue=[]
    def enqueue(image,category,text,evidence,details=None):
        queue.append(dict(image=image,category=category,issue=text,evidence_pointer=evidence,details=details,adjudication='unconfirmed',reviewer='',reason='',qc_answer=''))
    for c in checks:
        for issue in c['issues']:enqueue(issue['file_name'],'checker_after',f"{c['member']}: {issue['rule_id']} — {issue['description']}",c['report']+'/issues.csv')
    for delta in changes:
        for event in delta['events']:
            enqueue(event['file_name'],'xml_changed_not_adjudicated',f"{delta['member']} {event['event']}: {event.get('before_id','')} → {event.get('after_id','')}"+(f" ID {event['keypoint_id']}" if 'keypoint_id'in event else ''),'annotation-changes.csv')
    for row in four['keypoints']:
        if row['disagreement_after'] or row['transition']=='no_longer_detected':
            enqueue(row['file_name'],'agreement_transition_not_verdict',f"HUNG/HAI {row['seat_before']} ID {row['keypoint_id']}: {row['transition']}",'four-keypoints.csv')
    for row in four['box_fields']:
        if row['disagreement_after']:enqueue(row['file_name'],'box_disagreement',f"HUNG/HAI {row['field']}: {row['hung_id']} ↔ {row['hai_id']}",'four-box-fields.csv')
    if full:
        for row in ha_comparisons['after']:
            if row['differences']:enqueue(row['file_name'],'ha_hai_after_disagreement','HA/HAI AFTER: '+', '.join(row['differences']),'ha-hai-after.csv',row)
    for name in names(range(1,21)):
        enqueue(name,'visual_qc_pending','Cần reviewer quan sát ảnh: độ đầy đủ, lớp/seat/age/belt, biên box, occluded và pose nếu thuộc scope. Chưa có bằng chứng hoàn tất QC từng ảnh.','data/images/'+name)
    if ha_preserved:
        ha_run=ROOT/previous['run']
        ha_comparison=ha_run/'ha-hai-before.json'
        if ha_comparison.exists():
            for row in json.loads(ha_comparison.read_text(encoding='utf-8')):
                enqueue(row['file_name'],'ha_hai_initial_before','HA BEFORE / HAI independent BEFORE: '+', '.join(row['differences']),str(ha_comparison.relative_to(ROOT)),row)
        ha_check=previous.get('ha_checker')
        if ha_check:
            for issue in ha_check['issues']:enqueue(issue['file_name'],'ha_checker_before',issue['rule_id']+': '+issue['description'],ha_check['report']+'/issues.csv',issue)
    for name in names(range(11,21)):
        if not full:enqueue(name,'ha_after_pending' if ha_preserved else 'ha_pending',
            'Đã nhận và khóa HA BEFORE; chưa nhận HA_oms_after.xml.' if ha_preserved else 'Chưa nhận HA BEFORE/AFTER.',
            'work/inbox/before/HA_oms_before.xml')
    csv_dump(run/'review-queue.csv',queue);dump(run/'review-queue.json',queue)
    for p,h in baseline.items():assert sha256(Path(p))==h,'Protected source/progress changed: '+p
    assert verify_hai()==original
    for r in receipts:
        assert sha256(ROOT/r['copy'])==r['sha256']
        if r['source']:assert sha256(Path(r['source']))==r['sha256']
    result=dict(run=str(run.relative_to(ROOT)),complete_primary_after=bool(full),ha_before_preserved=bool(ha_preserved),
        pending_files=[] if full else (['HA_oms_after.xml'] if ha_preserved else ['HA_oms_before.xml','HA_oms_after.xml']),merge=merges,checker_summary=summary,
        change_summary=[{k:d[k] for k in ['member','kind','summary','xml_bytes_identical']} for d in changes],
        four_version_summary=four['summary'],merge_checker=merge_check,queue_count=len(queue),source_and_existing_progress_preserved=True)
    dump(run/'status.json',result);dump(ROOT/'reports/rounds/latest.json',result)
    # Small runtime descriptor: loaded by the existing Inspector after a necessary code refresh.
    descriptor=dict(run=str(run.relative_to(ROOT)),primary_after=str(targets.relative_to(ROOT)),
        primary_expected=names(range(1,21) if full else range(1,11)),
        independent_after='work/independent/after',queue=str((run/'review-queue.json').relative_to(ROOT)),
        after_checks=[dict(member=c['member'],issues=str((ROOT/c['report']/'issues.csv').relative_to(ROOT))) for c in checks],
        primary_issues=str((ROOT/merge_check['report']/'issues.csv').relative_to(ROOT)))
    descriptor_path=ROOT/'work/visual_qc/rounds.json'
    if descriptor_path.exists():
        old_descriptor=json.loads(descriptor_path.read_text(encoding='utf-8'))
        if old_descriptor.get('review_workspace_id'):descriptor['review_workspace_id']=old_descriptor['review_workspace_id']
    dump(ROOT/'work/visual_qc/rounds.json',descriptor)
    print(json.dumps({k:result[k] for k in ['run','pending_files','checker_summary','change_summary','four_version_summary','queue_count']},ensure_ascii=False,indent=2))


if __name__=='__main__':main()

"""Export Hai's saved CVAT AFTER using the existing local API mechanism.

Never overwrites the original independent export or an existing differing AFTER.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(0,str(ROOT/'work/independent'))
sys.path.insert(0,str(ROOT/'work'))
import cvat_independent as cv
import audit_independent as audit
from day22_before import verify_hai
from merge_cvat import sha256, manifest_by_name, audit_xml


def main():
    original=verify_hai()
    original_seal=sha256(ROOT/'work/independent/SHA256SUMS.txt')
    target=ROOT/'work/independent/after'; target.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence=ROOT/'reports/independent_after'/stamp;evidence.mkdir(parents=True)
    manifest=manifest_by_name(ROOT/'work/images.jsonl')
    cv.OUT=target  # Reuse exporter without touching the immutable BEFORE.
    verified=[]
    with cv.api_session() as api:
        for spec,tid,jid in zip(cv.SPECS,[75,76],[64,65]):
            result=cv.verify(api,{'id':tid},spec,manifest,False)
            if not any(result['annotation_counts'].values()):raise ValueError('Server annotations empty')
            xml=target/(spec['kind']+'.xml')
            if not xml.exists():cv.export_xml(api,result)
            task=api('GET',f'/api/tasks/{tid}')
            saved=api('GET',f'/api/tasks/{tid}/annotations/')
            job=api('GET',f'/api/jobs/{jid}/annotations/')
            for k in ['tags','shapes','tracks']:
                assert sorted(saved[k],key=lambda r:r['id'])==sorted(job[k],key=lambda r:r['id'])
            assert not saved['tags'] and not saved['tracks']
            root=ET.fromstring(xml.read_bytes())
            assert datetime.fromisoformat(root.findtext('./meta/task/updated'))==datetime.fromisoformat(task['updated_date']), 'Existing AFTER differs from current server; preserved, choose a new version explicitly'
            audit_xml(xml,spec['kind'],spec['files'],manifest)
            audit.check_xml_schema(root,cv.labels_for(spec))
            labels={l['id']:l for l in audit.flat_labels(result['labels'])}
            def api_shape(s):
                r=audit.canonical_api(s,labels);r['group_id']=s.get('group',0)
                if s['type']=='skeleton':r['elements']=[api_shape(x) for x in sorted(s['elements'],key=lambda e:int(labels[e['label_id']]['name']))]
                return r
            def xml_shape(s):
                r=audit.canonical_xml(s);r['group_id']=int(s.get('group_id','0'))
                if s.tag=='skeleton':r['elements']=[xml_shape(x) for x in sorted(s.findall('points'),key=lambda e:int(e.get('label')))]
                return r
            total=0
            for image in root.findall('image'):
                frame=int(image.get('id'))
                left=sorted([api_shape(s) for s in saved['shapes'] if s['frame']==frame],key=audit.key)
                right=sorted([xml_shape(s) for s in image if s.tag in {'box','skeleton'}],key=audit.key)
                audit.compare(left,right,image.get('name'));total+=len(left)
            assert total==len(saved['shapes'])
            (evidence/f'task-{tid}.json').write_text(json.dumps(dict(task_updated=task['updated_date'],task_annotations=saved,job_annotations=job,labels=result['labels']),indent=2)+'\n',encoding='utf-8')
            verified.append(dict(kind=spec['kind'],task_id=tid,job_id=jid,sha256=sha256(xml),server_matches_xml=True,group_ids_checked=True,**{'annotations':total}))
    seal=''.join(r['sha256']+'  '+r['kind']+'.xml\n' for r in verified)
    checksum=target/'SHA256SUMS.txt'
    if checksum.exists():assert checksum.read_text(encoding='utf-8')==seal,'Existing AFTER seal mismatch'
    else:
        with checksum.open('x',encoding='utf-8',newline='\n') as f:f.write(seal)
    assert verify_hai()==original and sha256(ROOT/'work/independent/SHA256SUMS.txt')==original_seal
    report=dict(original_seal_preserved=True,after=verified,evidence=str(evidence.relative_to(ROOT)))
    (evidence/'verification.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    (ROOT/'reports/independent_after/latest.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()

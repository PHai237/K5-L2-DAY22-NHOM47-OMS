"""OMS Visual QC & Agreement Inspector: loopback-only, read-only annotations."""
from __future__ import annotations

import argparse
import copy
import csv
import hashlib
import io
import json
import math
import os
import re
import shutil
import sys
import tempfile
import uuid
from collections import Counter
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml
from merge_cvat import audit_xml, manifest_by_name, sha256
from compare_independent import compare_boxes
from oms_lab.normalize import normalize_xml
from oms_lab.pose_score import score_pose
from oms_lab.qc import pose_scope

ASSETS = Path(__file__).resolve().parent / 'visual_qc_assets'
REVIEW_FIELDS = ('image', 'issue', 'status', 'reason', 'reviewer')
STATUSES = {'open', 'confirmed', 'ignored', 'fixed'}
OMS_INDEPENDENT = [f'd22_wb{i:02d}.jpg' for i in [8, 11, 13, 15, 17]]
POSE_INDEPENDENT = [f'd22_wb{i:02d}.jpg' for i in [8, 13, 20]]


def pose_pair(a, b, thresholds):
    left = {p['id']: p for p in a['points']}
    right = {p['id']: p for p in b['points']}
    points = []
    for pid in range(1, 18):
        x, y = left.get(pid), right.get(pid)
        if x is None or y is None:
            raise ValueError('Skeleton lacks ID ' + str(pid))
        comparable = x['state'] != 'outside' and y['state'] != 'outside'
        dx = abs(x['x']-y['x']) if comparable else None
        dy = abs(x['y']-y['y']) if comparable else None
        def tolerance(p):
            return None if p['state']=='outside' else thresholds['pose_visible_tol_px' if p['state']=='visible' else 'pose_occluded_tol_px']
        tx, ty = tolerance(x), tolerance(y)
        points.append(dict(id=pid, primary=x, independent=y, geometry_comparable=comparable,
            abs_dx=dx, abs_dy=dy, distance_px=math.hypot(dx,dy) if comparable else None,
            primary_tolerance=tx, independent_tolerance=ty,
            exceeds_primary=(max(dx,dy)>tx if comparable else None),
            exceeds_independent=(max(dx,dy)>ty if comparable else None), state_differs=x['state']!=y['state']))
    def neutral_score(raw):
        return dict(state_agreement=raw['state_accuracy'], state_support=raw['state_support'],
            visible_coordinate_agreement=raw['visible_pck'], visible_support=raw['visible_support'],
            occluded_coordinate_agreement=raw['occluded_pck'], occluded_support=raw['occluded_support'])
    return dict(primary_id=a['annotation_uid'], independent_id=b['annotation_uid'], seat=a['seat'],
        primary_scope=pose_scope(a['points']), independent_scope=pose_scope(b['points']), points=points,
        score_using_primary_states=neutral_score(score_pose(a['points'],b['points'],thresholds)),
        score_using_independent_states=neutral_score(score_pose(b['points'],a['points'],thresholds)))


def seat_pose_comparison(file_name, primary_poses, independent_poses, primary_boxes, independent_boxes, thresholds):
    """Never pair across images or seats; duplicate people/skeletons block pairing."""
    def same(rows):
        return [r for r in rows if r['file_name']==file_name]
    a, b = same(primary_poses), same(independent_poses)
    boxes_a, boxes_b = same(primary_boxes), same(independent_boxes)
    count_a = Counter(r.get('seat') for r in boxes_a if r['label']=='person')
    count_b = Counter(r.get('seat') for r in boxes_b if r['label']=='person')
    pairs, warnings, un_a, un_b = [], [], [], []
    for seat in sorted({r.get('seat') for r in a+b}, key=str):
        left, right = [r for r in a if r.get('seat')==seat], [r for r in b if r.get('seat')==seat]
        ambiguous = len(left)>1 or len(right)>1 or count_a[seat]>1 or count_b[seat]>1
        if seat not in {'S3','S4','S5'} or ambiguous:
            warnings.append(dict(seat=seat, kind='ambiguous_seat' if ambiguous else 'invalid_seat',
                primary_skeletons=len(left), independent_skeletons=len(right),
                primary_persons=count_a[seat], independent_persons=count_b[seat],
                message='Không tự ghép: cùng seat có nhiều person/skeleton hoặc seat không hợp lệ. Reviewer cần đối chiếu người trên ảnh.'))
            un_a.extend(left); un_b.extend(right)
        elif len(left)==1 and len(right)==1:
            pairs.append(pose_pair(left[0],right[0],thresholds))
        else:
            un_a.extend(left); un_b.extend(right)
    return dict(pairs=pairs,warnings=warnings,unmatched_primary=un_a,unmatched_independent=un_b,
                method='same_image_unique_observable_seat; blocked when duplicate person or skeleton')


def load_annotations(path, kind, expected, manifest):
    _, audit = audit_xml(path,kind,expected,manifest)
    payload = normalize_xml(path,manifest)
    if payload['warnings']:
        raise ValueError(f'{path.name}: parse warnings: {payload["warnings"]}')
    names = {r['image_uid']:r['file_name'] for r in payload['images']}
    for field in ['boxes','poses']:
        for row in payload[field]:
            row['file_name']=names[row['image_uid']]
    return payload, audit


def read_issues(path, side):
    with path.open(encoding='utf-8-sig',newline='') as stream:
        header=stream.readline(); stream.seek(0)
        reader=csv.DictReader(stream,delimiter=';' if ';' in header else ',')
        required={'rule_id','severity','file_name','description'}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError('Invalid checker issues.csv header: '+str(path))
        return [dict(row,side=side,source=path.name) for row in reader]


def validate_review(record, images):
    allowed=set(REVIEW_FIELDS)|{'comment','id','context'}
    if not isinstance(record,dict) or any(not isinstance(v,str) for v in record.values()):
        raise ValueError('Review fields must be text entered by the reviewer')
    if set(record)-allowed:
        raise ValueError('Unknown review fields')
    clean={k: record.get(k,'').strip() for k in (*REVIEW_FIELDS,'comment','id','context')}
    if clean['image'] not in images:
        raise ValueError('Select an original class-b filename')
    if clean['status'] not in STATUSES:
        raise ValueError('Select status open, confirmed, ignored or fixed')
    if not all(clean[k] for k in REVIEW_FIELDS):
        raise ValueError('Issue, status, reason and reviewer must be entered explicitly')
    if any(len(v)>6000 for v in clean.values()):
        raise ValueError('Review field too long (maximum 6000 characters)')
    return clean


def export_review_csv(records, images):
    stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=REVIEW_FIELDS,lineterminator='\n')
    writer.writeheader()
    for item in records:
        row=validate_review({k:v for k,v in item.items() if k in set(REVIEW_FIELDS)|{'comment','id','context'}},images)
        if row['comment']:
            row['reason']+='\nNhận xét: '+row['comment']
        if row['context']:
            row['reason']+='\nNguồn đối chiếu: '+row['context']
        writer.writerow({k:row[k] for k in REVIEW_FIELDS})
    return ('\ufeff'+stream.getvalue()).encode('utf-8')


class ReviewStore:
    def __init__(self,folder,dataset_id,images):
        self.path=folder/dataset_id/'reviews.json'
        self.dataset_id=dataset_id
        self.images=set(images)
        self.state={'dataset_id':dataset_id,'revision':0,'records':[]}
        if self.path.exists():
            state=json.loads(self.path.read_text(encoding='utf-8'))
            if state['dataset_id']!=dataset_id:
                raise ValueError('Review dataset fingerprint differs')
            for record in state['records']:
                validate_review({k:v for k,v in record.items() if k!='saved_at'},self.images)
            self.state=state

    def save(self,record,revision):
        if type(revision) is not int or revision!=self.state['revision']:
            raise RuntimeError('Progress changed in another tab; reload progress before saving')
        clean=validate_review(record,self.images)
        records=copy.deepcopy(self.state['records'])
        if clean['id']:
            positions=[i for i,r in enumerate(records) if r['id']==clean['id']]
            if len(positions)!=1:
                raise ValueError('Saved review ID not found')
        else:
            clean['id']=uuid.uuid4().hex
            positions=[]
        clean['saved_at']=datetime.now(timezone.utc).isoformat()
        if positions: records[positions[0]]=clean
        else: records.append(clean)
        new={'dataset_id':self.dataset_id,'revision':revision+1,'records':records}
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.path.parent,delete=False,suffix='.tmp') as f:
            json.dump(new,f,ensure_ascii=False,indent=2); f.write('\n')
            temp=Path(f.name)
        try: os.replace(temp,self.path)
        finally:
            if temp.exists(): temp.unlink()
        self.state=new
        return copy.deepcopy(new)


class Inspector:
    def __init__(self,root,primary_oms,primary_pose,independent_oms,independent_pose,
                 issues=(),state_dir=None,primary_expected=None):
        self.root=root
        self.manifest_path=root/'work/images.jsonl'
        self.manifest={n:r for n,r in manifest_by_name(self.manifest_path).items() if re.fullmatch(r'd22_wb\d{2}\.jpg',n)}
        expected=[f'd22_wb{i:02d}.jpg' for i in range(1,21)]
        if set(self.manifest)!=set(expected):
            raise ValueError('Requires all 20 class-b images in work/images.jsonl')
        self.threshold_path=root/'config/thresholds.yaml'
        self.thresholds=yaml.safe_load(self.threshold_path.read_text(encoding='utf-8'))
        self.images_dir=root/'data/images'
        self.hashes={self.manifest_path:sha256(self.manifest_path),self.threshold_path:sha256(self.threshold_path)}
        for path in [root/'config/cvat_oms_labels.json',root/'config/cvat_pose_labels.json',root/'config/seat_maps/zoe_rear.json']:
            self.hashes[path]=sha256(path)
        for name,row in self.manifest.items():
            path=self.images_dir/name
            if not path.is_file() or sha256(path)!=row['sha256']:
                raise ValueError('Original JPEG missing or SHA mismatch: '+name)
        pose_scope_names=[n for n,r in self.manifest.items() if r['pose_required']]
        if len(pose_scope_names)!=8:
            raise ValueError('Manifest must specify 8 pose images')
        self.expected={'primary':{'oms':expected,'pose':pose_scope_names},
                       'independent':{'oms':OMS_INDEPENDENT,'pose':POSE_INDEPENDENT}}
        self.datasets={}; self.audits=[]; self.available={}
        for side,paths in [('primary',{'oms':primary_oms,'pose':primary_pose}),
                           ('independent',{'oms':independent_oms,'pose':independent_pose})]:
            self.datasets[side]={'images':[],'boxes':[],'poses':[]}
            self.available[side]={}
            for kind,path in paths.items():
                scope=self.expected[side][kind]
                if side=='primary' and kind=='oms' and primary_expected is not None:
                    scope=primary_expected
                data,audit=load_annotations(path,kind,scope,self.manifest)
                if side=='independent':
                    seal=path.parent/'SHA256SUMS.txt'
                    if seal.exists():
                        sealed={line.split(maxsplit=1)[1]:line.split(maxsplit=1)[0] for line in seal.read_text(encoding='utf-8').splitlines() if line.strip()}
                        if sealed.get(path.name)!=sha256(path):
                            raise ValueError('Independent XML seal mismatch: '+path.name)
                        self.hashes[seal]=sha256(seal)
                self.hashes[path]=sha256(path)
                self.audits.append(dict(side=side,**audit))
                self.available[side][kind]={r['file_name'] for r in data['images']}
                for field in self.datasets[side]: self.datasets[side][field].extend(data[field])
        self.issues=[]
        for path,side in issues:
            self.issues.extend(read_issues(path,side)); self.hashes[path]=sha256(path)
        fingerprint='\n'.join(f'{p.resolve()}:{h}' for p,h in sorted(self.hashes.items(),key=lambda item:str(item[0])))
        self.dataset_id=hashlib.sha256(fingerprint.encode()).hexdigest()[:20]
        self.store=ReviewStore(state_dir or root/'work/visual_qc',self.dataset_id,self.manifest)
        self.edges=self.skeleton_edges(root/'config/cvat_pose_labels.json')
        self.after_model=None
        self.round_queue=[]

    def configure_rounds(self,descriptor):
        """Add AFTER views without moving, replacing or reclassifying saved reviews."""
        def local(value):
            path=(self.root/value).resolve()
            if not path.is_relative_to(self.root.resolve()):raise ValueError('Round source outside workspace')
            return path
        config=json.loads(descriptor.read_text(encoding='utf-8'))
        workspace=config.get('review_workspace_id')
        if workspace:
            if not re.fullmatch(r'[0-9a-f]{20}',workspace):raise ValueError('Invalid review workspace')
            self.store=ReviewStore(self.store.path.parent.parent,workspace,self.manifest)
        primary=local(config['primary_after']);independent=local(config['independent_after'])
        issues=[(local(config['primary_issues']),'primary')]
        issues.extend((local(r['issues']),'independent') for r in config['after_checks'] if r['member']=='HAI')
        after=Inspector(self.root,primary/'oms.xml',primary/'pose.xml',independent/'oms.xml',independent/'pose.xml',
            issues=issues,primary_expected=config.get('primary_expected', [f'd22_wb{i:02d}.jpg' for i in range(1,11)]))
        self.after_model=after
        queue=local(config['queue']);self.round_queue=json.loads(queue.read_text(encoding='utf-8'))
        self.hashes.update(after.hashes);self.hashes[queue]=sha256(queue);self.hashes[descriptor]=sha256(descriptor)

    @staticmethod
    def skeleton_edges(path):
        from xml.etree import ElementTree as ET
        config=json.loads(path.read_text(encoding='utf-8'))
        svg=ET.fromstring('<svg>'+config[0]['svg']+'</svg>')
        return [[int(n.get('data-node-from')),int(n.get('data-node-to'))] for n in svg if n.get('data-type')=='edge']

    def assert_unchanged(self):
        for path,h in self.hashes.items():
            try: current=sha256(path)
            except OSError:
                raise RuntimeError('Input unavailable; restore the source or restart Inspector with the new dataset.') from None
            if current!=h:
                raise RuntimeError('Input changed; restart Inspector to load a new dataset. No source was modified by Inspector.')

    def coverage(self,side,kind,name):
        if name in self.available[side][kind]: return 'available'
        if name not in self.expected[side][kind]: return 'out_of_scope'
        return 'pending'

    def image_data(self,name,primary_phase='before',independent_phase='before'):
        if primary_phase not in {'before','after'} or independent_phase not in {'before','after'}:raise ValueError('Unknown phase')
        if 'after' in {primary_phase,independent_phase} and self.after_model is None:raise ValueError('AFTER not loaded')
        view=copy.copy(self)
        primary=self.after_model if primary_phase=='after' else self
        independent=self.after_model if independent_phase=='after' else self
        view.datasets={'primary':primary.datasets['primary'],'independent':independent.datasets['independent']}
        view.available={'primary':primary.available['primary'],'independent':independent.available['independent']}
        view.issues=[r for r in primary.issues if r['side'] in {'primary','external'}]+[r for r in independent.issues if r['side']=='independent']
        result=view._image_data(name)
        result['versions']={'primary':primary_phase,'independent':independent_phase,
            'primary_fingerprint':primary.dataset_id,'independent_fingerprint':independent.dataset_id}
        result['round_queue']=[q for q in self.round_queue if q['image']==name]
        for q in result['round_queue']:
            result['problems'].append(dict(key=str(len(result['problems'])),text=f"[{q['category']}] {q['issue']}",category='round_evidence'))
        return result

    def _image_data(self,name):
        if name not in self.manifest: raise ValueError('Unknown image')
        sides={}
        for side,data in self.datasets.items():
            sides[side]=dict(boxes=[r for r in data['boxes'] if r['file_name']==name],
                poses=[r for r in data['poses'] if r['file_name']==name],
                oms_status=self.coverage(side,'oms',name),pose_status=self.coverage(side,'pose',name))
        a,b=sides['primary'],sides['independent']
        boxes=compare_boxes(a['boxes'],b['boxes'],self.thresholds,name,'Primary','Independent') if a['oms_status']==b['oms_status']=='available' else []
        poses=seat_pose_comparison(name,a['poses'],b['poses'],a['boxes'],b['boxes'],self.thresholds) if a['pose_status']==b['pose_status']=='available' else None
        # Also warn about ambiguous identities in single-side data, even without a second export.
        identity_warnings=[]
        for side,data in sides.items():
            for kind,rows in [('person',[r for r in data['boxes'] if r['label']=='person']),('skeleton',data['poses'])]:
                for seat,count in Counter(r['seat'] for r in rows).items():
                    if count>1:
                        identity_warnings.append(f'{side}: {count} {kind} cùng {seat}; không tự ghép người.')
            if data['oms_status']=='available':
                person_seats={r['seat'] for r in data['boxes'] if r['label']=='person'}
                for sk in data['poses']:
                    if sk['seat'] not in person_seats:
                        identity_warnings.append(f"{side}: Pose {sk['annotation_uid']} ở {sk['seat']} chưa có person OMS cùng seat; cần đối chiếu ảnh.")
        problems=[]
        def add(text,category): problems.append(dict(key=str(len(problems)),text=text,category=category))
        for issue in self.issues:
            if issue['file_name']==name:
                add(f"[{issue['side']}/{issue['severity']}] {issue['rule_id']}: {issue['description']}",'checker')
        for warning in identity_warnings: add(warning,'identity')
        for row in boxes:
            if row['differences']:
                add(f"OMS {row['kind']}: {row.get('left_id','')} ↔ {row.get('right_id','')} | {', '.join(row['differences'])}",'oms_comparison')
        if poses:
            for pair in poses['pairs']:
                counts=sum(p['state_differs'] or bool(p['exceeds_primary']) or bool(p['exceeds_independent']) for p in pair['points'])
                if counts: add(f"Pose {pair['seat']}: {counts}/17 điểm khác trạng thái hoặc vượt ngưỡng tọa độ",'pose_comparison')
            for side in ['primary','independent']:
                for sk in poses['unmatched_'+side]:
                    add(f"Pose chưa ghép {side}: {sk['annotation_uid']}, seat={sk['seat']} (chưa phải lỗi xác nhận)",'pose_unmatched')
        add('Quan sát ảnh: người/ghế trẻ/item, seat, age, belt, occluded và độ đầy đủ pose','manual')
        return dict(name=name,width=self.manifest[name]['width'],height=self.manifest[name]['height'],
            sides=sides,box_comparison=boxes,pose_comparison=poses,identity_warnings=identity_warnings,
            checker_issues=[r for r in self.issues if r['file_name']==name],problems=problems)

    def catalog(self):
        self.assert_unchanged()
        return dict(title='OMS Visual QC & Agreement Inspector',dataset_id=self.dataset_id,
            available_versions=['before','after'] if self.after_model else ['before'],
            version_fingerprints={'before':self.dataset_id,'after':self.after_model.dataset_id if self.after_model else None},
            review_workspace_id=self.store.dataset_id,
            pending_after_oms=([n for n in self.manifest if self.after_model.coverage('primary','oms',n)=='pending'] if self.after_model else None),
            thresholds=self.thresholds,edges=self.edges,
            images=[dict(name=n,width=r['width'],height=r['height'],
                primary_oms=self.coverage('primary','oms',n),primary_pose=self.coverage('primary','pose',n),
                independent_oms=self.coverage('independent','oms',n),independent_pose=self.coverage('independent','pose',n)) for n,r in self.manifest.items()],
            source_audits=self.audits,checksums=[dict(file=str(p),sha256=h) for p,h in self.hashes.items()],
            notices=['Independent không phải gold.','Agreement không phải accuracy.',
                     'Checker sạch không chứng minh nhãn đúng.','Reviewer phải quan sát ảnh và quyết định.'],
            pending_oms=[n for n in self.manifest if self.coverage('primary','oms',n)=='pending'])


def make_server(inspector,port=8765):
    class Handler(BaseHTTPRequestHandler):
        protocol_version='HTTP/1.0'

        def send(self,status,data,mime='application/json; charset=utf-8',extra=None):
            if isinstance(data,(dict,list)): data=json.dumps(data,ensure_ascii=False,allow_nan=False).encode('utf-8')
            if isinstance(data,str): data=data.encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type',mime); self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            for k,v in (extra or {}).items(): self.send_header(k,v)
            self.end_headers(); self.wfile.write(data)

        def local_request(self):
            allowed={f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'}
            if self.headers.get('Host') not in allowed: raise PermissionError('Local host only')
            origin=self.headers.get('Origin')
            if origin and origin not in {'http://'+h for h in allowed}: raise PermissionError('Local origin only')

        def do_GET(self):
            try:
                self.local_request()
                url=urlsplit(self.path)
                path=url.path
                static={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/style.css':('style.css','text/css; charset=utf-8')}
                if path in static:
                    name,mime=static[path]; return self.send(200,(ASSETS/name).read_bytes(),mime)
                if path=='/api/catalog': return self.send(200,inspector.catalog())
                if path=='/api/reviews': return self.send(200,inspector.store.state)
                if path=='/api/review-log.csv':
                    inspector.assert_unchanged()
                    return self.send(200,export_review_csv(inspector.store.state['records'],inspector.manifest),'text/csv; charset=utf-8',{'Content-Disposition':'attachment; filename="review_log.csv"'})
                if path in {'/api/image','/image'}:
                    inspector.assert_unchanged()
                    name=parse_qs(url.query).get('name',[''])[0]
                    if name not in inspector.manifest: raise ValueError('Unknown image')
                    if path=='/api/image':
                        query=parse_qs(url.query)
                        return self.send(200,inspector.image_data(name,query.get('primary',['before'])[0],query.get('independent',['before'])[0]))
                    file=inspector.images_dir/name
                    if sha256(file)!=inspector.manifest[name]['sha256']: raise RuntimeError('JPEG SHA mismatch')
                    self.send_response(200); self.send_header('Content-Type','image/jpeg')
                    self.send_header('Content-Length',str(file.stat().st_size)); self.send_header('Cache-Control','no-store')
                    self.send_header('X-Content-Type-Options','nosniff'); self.end_headers()
                    with file.open('rb') as f: shutil.copyfileobj(f,self.wfile,64*1024)
                    return
                if path=='/favicon.ico': return self.send(204,b'','image/x-icon')
                return self.send(404,{'error':'Not found'})
            except PermissionError as exc: self.send(403,{'error':str(exc)})
            except (ValueError,KeyError) as exc: self.send(400,{'error':str(exc)})
            except RuntimeError as exc: self.send(409,{'error':str(exc)})
            except (BrokenPipeError,ConnectionResetError): pass
            except OSError: self.send(500,{'error':'Local file unavailable; check the source and server log.'})

        def do_POST(self):
            try:
                self.local_request()
                if self.path!='/api/reviews': return self.send(404,{'error':'Not found'})
                if self.headers.get('X-OMS-QC')!='1' or self.headers.get('Content-Type')!='application/json':
                    raise PermissionError('Expected local JSON review request')
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=65536: raise ValueError('Invalid request size')
                value=json.loads(self.rfile.read(size))
                inspector.assert_unchanged()
                self.send(200,inspector.store.save(value['record'],value['revision']))
            except PermissionError as exc: self.send(403,{'error':str(exc)})
            except (ValueError,KeyError,TypeError) as exc: self.send(400,{'error':str(exc)})
            except RuntimeError as exc: self.send(409,{'error':str(exc)})
            except OSError: self.send(500,{'error':'Could not save local progress; check free disk space and permissions.'})

        def log_message(self,fmt,*args):
            # No image/XML content, review text, or credentials are logged.
            sys.stderr.write('%s %s\n'%(self.log_date_time_string(),fmt%args))

    return HTTPServer(('127.0.0.1',port),Handler)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--port',type=int,default=8765)
    p.add_argument('--primary-oms',type=Path)
    p.add_argument('--primary-pose',type=Path)
    p.add_argument('--independent-oms',type=Path,default=ROOT/'work/independent/oms.xml')
    p.add_argument('--independent-pose',type=Path,default=ROOT/'work/independent/pose.xml')
    p.add_argument('--issues',type=Path,action='append',help='Additional checker CSV, labeled external')
    p.add_argument('--state-dir',type=Path,default=ROOT/'work/visual_qc')
    args=p.parse_args()
    official=(ROOT/'exports/before/oms.xml').exists() and (ROOT/'exports/before/pose.xml').exists()
    folder=ROOT/('exports/before' if official else 'work/before_partial')
    primary_oms=args.primary_oms or folder/'oms.xml'; primary_pose=args.primary_pose or folder/'pose.xml'
    primary_expected=None if official or args.primary_oms else [f'd22_wb{i:02d}.jpg' for i in range(1,11)]
    issues=[]
    latest=ROOT/'reports/before_intake/latest.json'
    if latest.exists():
        record=json.loads(latest.read_text(encoding='utf-8'))
        run=ROOT/record['run']
        for key,side in [('MERGED','primary'),('HAI_oms','independent'),('HAI_pose','independent')]:
            path=run/'checker'/key/'issues.csv'
            if not path.exists() and (run/'member-checks.json').exists():
                cached=json.loads((run/'member-checks.json').read_text(encoding='utf-8'))
                entry=next((r for r in cached if r.get('key')==key),None)
                if entry:path=ROOT/entry['report']/'issues.csv'
            matching = (all(record.get('merge',{}).get(k,{}).get('sha256')==sha256(s) for k,s in [('oms',primary_oms),('pose',primary_pose)]) if side=='primary'
                        else all(record.get('hai_seal',{}).get(k+'.xml')==sha256(s) for k,s in [('oms',args.independent_oms),('pose',args.independent_pose)]))
            if path.exists() and matching: issues.append((path,side))
    issues.extend((path,'external') for path in args.issues or [])
    app=Inspector(ROOT,primary_oms,primary_pose,args.independent_oms,args.independent_pose,
                  issues=issues,state_dir=args.state_dir,primary_expected=primary_expected)
    descriptor=ROOT/'work/visual_qc/rounds.json'
    if descriptor.exists():app.configure_rounds(descriptor)
    server=make_server(app,args.port)
    print(f'OMS Visual QC & Agreement Inspector: http://127.0.0.1:{server.server_port}',flush=True)
    print(f'Dataset {app.dataset_id}; pending OMS: {len(app.catalog()["pending_oms"])}; saved reviews: {len(app.store.state["records"])}',flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__=='__main__':
    main()

import copy
import csv
import hashlib
import io
import json
import shutil
import threading
import urllib.error
import urllib.request
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from PIL import Image

from src.visual_qc import (
    Inspector, ReviewStore, export_review_csv, load_annotations, make_server,
    pose_pair, read_issues, seat_pose_comparison, validate_review,
    OMS_INDEPENDENT, POSE_INDEPENDENT,
)
from oms_lab.submission import _check_review_log

ROOT=Path(__file__).resolve().parents[1]
THR={'pose_visible_tol_px':5,'pose_occluded_tol_px':20}


def skeleton(seat='S3',name='d22_wb08.jpg',uid='p1',state='visible'):
    return dict(annotation_uid=uid,file_name=name,label='person',seat=seat,
        points=[dict(id=i,state=state,x=None if state=='outside' else float(i*5),
                     y=None if state=='outside' else float(i*4)) for i in range(1,18)])


def box(seat='S3',name='d22_wb08.jpg',uid='b1'):
    return dict(annotation_uid=uid,file_name=name,label='person',seat=seat,
                age='adult',belt='unknown',can_review=False,occluded=False,bbox=[1.,2.,200.,300.])


def xml_file(path,names,pose=False):
    path.parent.mkdir(parents=True,exist_ok=True)
    root=ET.Element('annotations'); ET.SubElement(root,'version').text='1.1'
    for i,name in enumerate(names):
        image=ET.SubElement(root,'image',name=name,id=str(i),width='960',height='640')
        if pose:
            shape=ET.SubElement(image,'skeleton',label='person')
            for j in range(1,18):
                ET.SubElement(shape,'points',label=str(j),points=f'{j*5},{j*4}',outside='1' if j==17 else '0',occluded='1' if j==5 else '0')
            attrs={'seat':'S3'}
        else:
            shape=ET.SubElement(image,'box',label='person',xtl='1',ytl='2',xbr='200',ybr='300',occluded='0')
            attrs={'seat':'S3','age':'adult','belt':'unknown','can_review':'false'}
        for k,v in attrs.items(): ET.SubElement(shape,'attribute',name=k).text=v
    ET.ElementTree(root).write(path,encoding='utf-8')


@pytest.fixture
def setup_data(tmp_path):
    # Entirely synthetic fixtures, isolated from actual lab sources/progress.
    shutil.copytree(ROOT/'config',tmp_path/'config')
    (tmp_path/'work').mkdir(); images=tmp_path/'data/images'; images.mkdir(parents=True)
    jpeg=io.BytesIO(); Image.new('RGB',(960,640),'#345678').save(jpeg,format='JPEG'); raw=jpeg.getvalue()
    names=[f'd22_wb{i:02d}.jpg' for i in range(1,21)]
    pose_names=[names[i-1] for i in [1,3,4,5,8,9,13,20]]
    manifest=[]
    for i,name in enumerate(names):
        (images/name).write_bytes(raw)
        manifest.append(dict(file_name=name,image_uid=str(i),width=960,height=640,
                             pose_required=name in pose_names,sha256=hashlib.sha256(raw).hexdigest()))
    (tmp_path/'work/images.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in manifest),encoding='utf-8')
    paths=[tmp_path/'work/primary/oms.xml',tmp_path/'work/primary/pose.xml',
           tmp_path/'work/independent/oms.xml',tmp_path/'work/independent/pose.xml']
    for path,scope,pose in zip(paths,[names[:10],pose_names,OMS_INDEPENDENT,POSE_INDEPENDENT],[False,True,False,True]):
        xml_file(path,scope,pose)
    return tmp_path,paths,names[:10]


def app_from(setup):
    root,paths,expected=setup
    return Inspector(root,*paths,primary_expected=expected)


def test_readonly_loading_manifest_pending_and_out_of_scope(setup_data):
    root,paths,_=setup_data; before={p:p.read_bytes() for p in paths}
    app=app_from(setup_data)
    assert len(app.catalog()['images'])==20 and len(app.catalog()['pending_oms'])==10
    assert app.image_data('d22_wb13.jpg')['sides']['primary']['oms_status']=='pending'
    data=app.image_data('d22_wb20.jpg')
    assert data['sides']['independent']['oms_status']=='out_of_scope'
    assert data['box_comparison']==[]
    assert len(data['pose_comparison']['pairs'])==1
    assert all(p.read_bytes()==v for p,v in before.items())
    assert not app.store.path.exists()  # Never auto-create reviews.


@pytest.mark.parametrize('change',['missing','duplicate','dimensions'])
def test_xml_missing_duplicate_and_size_fail(setup_data,change):
    root,paths,expected=setup_data; tree=ET.parse(paths[0]); r=tree.getroot()
    if change=='missing': r.remove(r.find('image'))
    elif change=='duplicate': r.append(copy.deepcopy(r.find('image')))
    else: r.find('image').set('width','1')
    tree.write(paths[0],encoding='utf-8')
    with pytest.raises(ValueError): app_from(setup_data)


def test_wrong_seat_does_not_pair_and_different_image_never_pairs():
    a=skeleton(); b=skeleton('S5')
    r=seat_pose_comparison('d22_wb08.jpg',[a],[b],[],[],THR)
    assert not r['pairs'] and len(r['unmatched_primary'])==len(r['unmatched_independent'])==1
    b=skeleton(name='d22_wb13.jpg')
    assert not seat_pose_comparison('d22_wb08.jpg',[a],[b],[],[],THR)['pairs']


@pytest.mark.parametrize('ambiguous',['person','skeleton'])
def test_duplicate_same_seat_blocks_pairing(ambiguous):
    a,b=skeleton(),skeleton(uid='p2')
    ap=[a,copy.deepcopy(a)] if ambiguous=='skeleton' else [a]
    ab=[box(uid='a'),box(uid='b')] if ambiguous=='person' else []
    r=seat_pose_comparison('d22_wb08.jpg',ap,[b],ab,[],THR)
    assert r['pairs']==[] and r['warnings'][0]['kind']=='ambiguous_seat'


def test_visible_occluded_thresholds_outside_has_no_coordinates():
    a,b=skeleton(),skeleton(uid='p2')
    b['points'][0].update(x=a['points'][0]['x']+6,state='occluded')
    a['points'][1].update(state='outside',x=None,y=None)
    p=pose_pair(a,b,THR)['points']
    assert p[0]['exceeds_primary'] is True and p[0]['exceeds_independent'] is False
    assert p[0]['distance_px']==6 and p[0]['state_differs']
    assert p[1]['geometry_comparable'] is False and p[1]['distance_px'] is None and p[1]['abs_dx'] is None
    assert p[1]['state_differs']


def test_outside_pairs_state_only_even_without_shared_coordinates():
    r=seat_pose_comparison('d22_wb08.jpg',[skeleton(state='outside')],[skeleton(state='outside')],[],[],THR)
    assert len(r['pairs'])==1
    pair=r['pairs'][0]
    assert pair['score_using_primary_states']['state_agreement']==1
    assert pair['score_using_primary_states']['visible_support']==0
    assert all(p['distance_px'] is None for p in pair['points'])


def test_box_matching_attributes_and_unmatched_in_inspector(setup_data):
    app=app_from(setup_data); data=app.image_data('d22_wb08.jpg')
    assert data['box_comparison'][0]['iou']==1
    assert data['box_comparison'][0]['differences']==[]
    independent=next(b for b in app.datasets['independent']['boxes'] if b['file_name']=='d22_wb08.jpg')
    independent.update(seat='S5',age='child',belt='fastened',can_review=True,occluded=True)
    diff=app.image_data('d22_wb08.jpg')['box_comparison'][0]['differences']
    assert {'seat','age','belt','can_review','occluded'}<=set(diff)
    independent['bbox']=[500.,2.,700.,300.]
    rows=app.image_data('d22_wb08.jpg')['box_comparison']
    assert {r['kind'] for r in rows}=={'unmatched_left','unmatched_right'}
    assert all('not confirmed' in r['interpretation'] for r in rows)


def test_read_checker_csv_and_no_claim_when_clean(tmp_path):
    p=tmp_path/'issues.csv'
    p.write_text('rule_id,severity,file_name,description\nR_PENDING,REVIEW,d22_wb08.jpg,needs review\n',encoding='utf-8')
    rows=read_issues(p,'primary')
    assert rows[0]['side']=='primary' and rows[0]['rule_id']=='R_PENDING'
    p.write_text('bad,header\n',encoding='utf-8')
    with pytest.raises(ValueError): read_issues(p,'primary')


def review(**changes):
    r=dict(image='d22_wb08.jpg',issue='A test issue, with comma',status='open',reason='Test only; not a real QC decision.',reviewer='Fixture reviewer',comment='Test multiline\ncomment')
    r.update(changes); return r


@pytest.mark.parametrize('field,value',[('status',''),('status','release'),('reviewer',''),('reviewer',None),('reviewer',{'name':'test'}),('reason',''),('image','../secret')])
def test_review_requires_user_fields(field,value):
    with pytest.raises(ValueError): validate_review(review(**{field:value}),{'d22_wb08.jpg'})


def test_review_save_restart_export_schema_and_no_source_mutation(setup_data):
    root,paths,_=setup_data; before={p:p.read_bytes() for p in paths}
    app=app_from(setup_data)
    saved=app.store.save(review(),0)
    assert saved['revision']==1 and saved['records'][0]['status']=='open'
    store=ReviewStore(root/'work/visual_qc',app.dataset_id,app.manifest)
    assert store.state==saved
    with pytest.raises(RuntimeError): store.save(review(),0)
    csv_bytes=export_review_csv(store.state['records'],app.manifest)
    text=csv_bytes.decode('utf-8-sig'); rows=list(csv.DictReader(io.StringIO(text)))
    assert list(rows[0])==['image','issue','status','reason','reviewer']
    assert 'Test multiline\ncomment' in rows[0]['reason']
    (root/'qc').mkdir(); (root/'qc/review_log.csv').write_bytes(csv_bytes)
    _check_review_log(root,set(app.manifest))  # Instructor's real CSV validator.
    assert all(p.read_bytes()==v for p,v in before.items())


def test_independent_seal_and_changed_source_guard(setup_data):
    root,paths,_=setup_data
    seal=paths[2].parent/'SHA256SUMS.txt'
    seal.write_text('0'*64+'  oms.xml\n'+'0'*64+'  pose.xml\n',encoding='utf-8')
    with pytest.raises(ValueError,match='seal mismatch'): app_from(setup_data)
    seal.unlink()
    app=app_from(setup_data)
    paths[0].write_bytes(paths[0].read_bytes()+b'\n')
    with pytest.raises(RuntimeError,match='Input changed'): app.catalog()


def test_local_http_get_csv_post_origin_and_traversal(setup_data):
    app=app_from(setup_data); server=make_server(app,0)
    assert server.server_address[0]=='127.0.0.1'
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    try:
        with urllib.request.urlopen(base+'/api/catalog',timeout=3) as r:
            assert len(json.load(r)['images'])==20
        with urllib.request.urlopen(base+'/image?name=d22_wb08.jpg',timeout=3) as r:
            assert r.headers['Content-Type']=='image/jpeg' and r.read().startswith(b'\xff\xd8')
        with urllib.request.urlopen(base+'/api/review-log.csv',timeout=3) as r:
            assert r.read().decode('utf-8-sig')=='image,issue,status,reason,reviewer\n'
        for path in ['/image?name=../secret','/../work/independent/oms.xml']:
            with pytest.raises(urllib.error.HTTPError): urllib.request.urlopen(base+path,timeout=3)
        request=urllib.request.Request(base+'/api/reviews',data=json.dumps({'record':review(),'revision':0}).encode(),
            headers={'Content-Type':'application/json','X-OMS-QC':'1','Origin':'https://example.invalid'})
        with pytest.raises(urllib.error.HTTPError) as e: urllib.request.urlopen(request,timeout=3)
        assert e.value.code==403 and not app.store.state['records']
        request.remove_header('Origin')
        with urllib.request.urlopen(request,timeout=3) as r: assert json.load(r)['revision']==1
        with pytest.raises(urllib.error.HTTPError) as e: urllib.request.urlopen(request,timeout=3)
        assert e.value.code==409
    finally:
        server.shutdown();server.server_close();thread.join(timeout=3)


@pytest.mark.parametrize('primary', ['before','after'])
@pytest.mark.parametrize('independent', ['before','after'])
def test_four_version_selection_preserves_sources_and_saved_progress(setup_data,primary,independent):
    root,paths,expected=setup_data
    app=app_from(setup_data)
    saved=app.store.save(dict(id='',image='d22_wb08.jpg',issue='fixture review',status='open',reason='fixture reason',reviewer='fixture',comment=''),0)
    saved_bytes=app.store.path.read_bytes()
    after_root=root/'work/after'
    independent_after=root/'work/independent/after'
    after_root.mkdir(); independent_after.mkdir()
    for source,destination in zip(paths,[after_root/'oms.xml',after_root/'pose.xml',independent_after/'oms.xml',independent_after/'pose.xml']):
        shutil.copyfile(source,destination)
    # AFTER differs in a real annotation attribute, solely within the fixture.
    for target in [after_root/'oms.xml',independent_after/'oms.xml']:
        tree=ET.parse(target)
        for shape in tree.getroot().iter('box'): shape.set('occluded','1')
        tree.write(target,encoding='utf-8')
    issue=root/'work/empty-issues.csv';issue.write_text('rule_id,severity,file_name,image_uid,annotation_uids,seat,description\n',encoding='utf-8')
    queue=root/'work/queue.json';queue.write_text('[]',encoding='utf-8')
    descriptor=root/'work/rounds.json'
    descriptor.write_text(json.dumps(dict(primary_after='work/after',independent_after='work/independent/after',primary_issues='work/empty-issues.csv',after_checks=[],queue='work/queue.json',review_workspace_id=app.store.dataset_id)),encoding='utf-8')
    source_bytes={p:p.read_bytes() for p in paths}
    app.configure_rounds(descriptor)
    data=app.image_data('d22_wb08.jpg',primary,independent)
    assert data['sides']['primary']['boxes'][0]['occluded']==(primary=='after')
    assert data['sides']['independent']['boxes'][0]['occluded']==(independent=='after')
    assert app.store.state==saved and app.store.path.read_bytes()==saved_bytes
    assert all(p.read_bytes()==value for p,value in source_bytes.items())
    assert app.catalog()['available_versions']==['before','after']
    with pytest.raises(ValueError):app.image_data('d22_wb08.jpg','invalid','before')


def test_review_version_context_keeps_official_csv_columns():
    row=dict(id='',image='d22_wb08.jpg',issue='fixture issue',status='open',reason='fixture reason',reviewer='fixture',comment='',context='{"primary":"before","independent":"before"}')
    clean=validate_review(row,{'d22_wb08.jpg'})
    result=list(csv.DictReader(io.StringIO(export_review_csv([clean],{'d22_wb08.jpg'}).decode('utf-8-sig'))))
    assert set(result[0])=={'image','issue','status','reason','reviewer'}
    assert 'before' in result[0]['reason']

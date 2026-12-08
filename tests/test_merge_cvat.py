import copy
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest
from defusedxml.common import DefusedXmlException

from src.merge_cvat import audit_xml, build_merge, preflight_output, semantic, sha256, write_new_or_identical
from src.compare_independent import compare_boxes, compare_poses
from oms_lab.schema import parse_bool

ROOT = Path(__file__).resolve().parents[1]


def fixture_xml(tmp_path, name='one.xml', images=('d22_wb01.jpg',), pose=False):
    root = ET.Element('annotations')
    ET.SubElement(root, 'version').text = '1.1'
    ET.SubElement(root, 'meta').text = 'PRIVATE_LOCAL_METADATA'
    for i, image_name in enumerate(images):
        # Deliberately repeated/non-sequential local frame IDs.
        im = ET.SubElement(root, 'image', id='77', name=image_name, width='960', height='640')
        if pose:
            node = ET.SubElement(im, 'skeleton', label='person', group_id='7', source='manual', z_order='3')
            for pid in range(1, 18):
                ET.SubElement(node, 'points', label=str(pid), outside='1' if pid==17 else '0',
                    occluded='1' if pid==5 else '0', points=f'{pid}.123456,40.987654')
            attrs = {'seat': 'S3'}
        else:
            node = ET.SubElement(im, 'box', label='person', group_id='7', source='manual', occluded='1',
                xtl='1.123456', ytl='2.0000', xbr='300.01', ybr='400', z_order='4')
            attrs = {'seat':'S3', 'age':'adult', 'belt':'unknown', 'can_review':'false'}
        for key, value in attrs.items():
            ET.SubElement(node, 'attribute', name=key).text = value
    path = tmp_path / name
    ET.ElementTree(root).write(path, encoding='utf-8', xml_declaration=True)
    return path


def manifest(names):
    return {n: {'file_name':n, 'width':960, 'height':640, 'image_uid':str(i)} for i,n in enumerate(names)}


def modify(path, fn):
    root = ET.parse(path).getroot()
    fn(root)
    ET.ElementTree(root).write(path, encoding='utf-8')


def test_name_merge_ignores_frame_ids_orders_by_manifest_preserves_all_annotations(tmp_path):
    names = ['d22_wb01.jpg', 'd22_wb02.jpg']
    a = fixture_xml(tmp_path, 'a.xml', [names[1]])
    b = fixture_xml(tmp_path, 'b.xml', [names[0]])
    before = {p: p.read_bytes() for p in [a,b]}
    data, info = build_merge([(a,[names[1]]),(b,[names[0]])], 'oms', manifest(names), names)
    root = ET.fromstring(data)
    assert root.find('meta') is None and b'PRIVATE_LOCAL_METADATA' not in data
    assert [x.get('name') for x in root.findall('image')] == names
    assert [x.get('id') for x in root.findall('image')] == ['0','1']
    for out, src in zip(root.findall('image'), [b,a]):
        original = ET.parse(src).getroot().find('image')
        assert semantic(out, True) == semantic(original, True)
        assert out.find('box').get('xtl') == '1.123456'
        assert out.find('box').get('group_id') == '7'
    assert info['complete'] and info['annotation_trees_preserved']
    assert all(p.read_bytes()==raw for p,raw in before.items())


def test_skeleton_keeps_17_ids_coordinates_outside_occluded_seat_group(tmp_path):
    n = ['d22_wb01.jpg']
    src = fixture_xml(tmp_path, pose=True)
    before = sha256(src)
    data,_ = build_merge([(src,n)], 'pose', manifest(n), n)
    out = ET.fromstring(data).find('image/skeleton')
    assert out.get('group_id') == '7'
    assert semantic(out) == semantic(ET.parse(src).getroot().find('image/skeleton'))
    assert len(out.findall('points')) == 17
    assert parse_bool(out.find("points[@label='5']").get('occluded'))
    assert parse_bool(out.find("points[@label='17']").get('outside'))
    assert out.find("points[@label='17']").get('points') == '17.123456,40.987654'
    assert sha256(src) == before


def test_missing_scope_and_out_of_scope_are_rejected(tmp_path):
    names = ['d22_wb01.jpg', 'd22_wb02.jpg']
    src = fixture_xml(tmp_path)
    with pytest.raises(ValueError, match='missing='):
        audit_xml(src,'oms',names,manifest(names))
    with pytest.raises(ValueError, match='out_of_scope='):
        audit_xml(src,'oms',[names[1]],manifest(names))


def test_missing_merge_requires_explicit_partial_and_reports_missing(tmp_path):
    names = ['d22_wb01.jpg', 'd22_wb02.jpg']
    src = fixture_xml(tmp_path)
    with pytest.raises(ValueError, match='coverage'):
        build_merge([(src,names[:1])], 'oms', manifest(names), names)
    data, info = build_merge([(src,names[:1])], 'oms', manifest(names), names, partial=True)
    assert not info['complete'] and info['missing_images']==names[1:]
    assert len(ET.fromstring(data).findall('image'))==1  # No fabricated missing image.


def test_duplicate_images_within_and_across_sources_rejected(tmp_path):
    n=['d22_wb01.jpg']
    src=fixture_xml(tmp_path,images=n*2)
    with pytest.raises(ValueError, match='Duplicate image'):
        audit_xml(src,'oms',n,manifest(n))
    a=fixture_xml(tmp_path,'a.xml')
    b=fixture_xml(tmp_path,'b.xml')
    with pytest.raises(ValueError, match='across exports'):
        build_merge([(a,n),(b,n)],'oms',manifest(n),n)


@pytest.mark.parametrize('change', ['size','unknown_label','missing_attr','bad_enum','duplicate_attr','bad_flag','nan'])
def test_source_errors_rejected(tmp_path, change):
    n=['d22_wb01.jpg']; p=fixture_xml(tmp_path)
    def edit(root):
        im=root.find('image'); box=im.find('box')
        if change=='size': im.set('width','959')
        elif change=='unknown_label': box.set('label','made_up')
        elif change=='missing_attr': box.remove(box.find("attribute[@name='belt']"))
        elif change=='bad_enum': box.find("attribute[@name='seat']").text='S6'
        elif change=='duplicate_attr': box.append(copy.deepcopy(box.find('attribute')))
        elif change=='bad_flag': box.set('occluded','maybe')
        elif change=='nan': box.set('xtl','nan')
    modify(p,edit)
    with pytest.raises(ValueError): audit_xml(p,'oms',n,manifest(n))


@pytest.mark.parametrize('change',['missing','duplicate','outside_missing','invalid_points'])
def test_skeleton_errors_rejected(tmp_path,change):
    n=['d22_wb01.jpg']; p=fixture_xml(tmp_path,pose=True)
    def edit(root):
        sk=root.find('image/skeleton'); point=sk.find('points')
        if change=='missing': sk.remove(point)
        elif change=='duplicate': point.set('label','17')
        elif change=='outside_missing': del point.attrib['outside']
        else: point.set('points','1,2,3')
    modify(p,edit)
    with pytest.raises(ValueError): audit_xml(p,'pose',n,manifest(n))


def test_xml_entity_and_malformed_input_rejected(tmp_path):
    p=tmp_path/'bad.xml'
    p.write_text('<!DOCTYPE a [<!ENTITY xxe SYSTEM "file:///nonexistent">]><annotations/>',encoding='utf-8')
    with pytest.raises((ValueError, DefusedXmlException)):
        audit_xml(p,'oms',[],{})
    p.write_text('<annotations>',encoding='utf-8')
    with pytest.raises(ET.ParseError): audit_xml(p,'oms',[],{})


def test_overwrite_and_source_alias_refused_idempotent_output_allowed(tmp_path):
    source=fixture_xml(tmp_path)
    with pytest.raises(ValueError,match='aliases'):
        write_new_or_identical(source,source.read_bytes(),[source])
    out=tmp_path/'out.xml'
    write_new_or_identical(out,b'first',[source])
    before=out.stat().st_mtime_ns
    write_new_or_identical(out,b'first',[source])
    assert out.stat().st_mtime_ns==before
    with pytest.raises(FileExistsError): write_new_or_identical(out,b'changed',[source])
    assert out.read_bytes()==b'first'


def test_complete_twenty_image_merge_needs_no_frame_alignment(tmp_path):
    n=[f'd22_wb{i:02d}.jpg' for i in range(1,21)]
    paths=[fixture_xml(tmp_path,str(i)+'.xml',part) for i,part in enumerate([n[:5],n[5:10],n[10:]])]
    raw, info=build_merge(list(zip(paths,[n[:5],n[5:10],n[10:]])),'oms',manifest(n),n)
    assert info['complete'] and len(ET.fromstring(raw).findall('image'))==20


def test_official_box_pairing_cross_labels_and_unmatched_are_neutral():
    t={'association_iou':.5,'iou_pass':{'small_min_px':20,'small_max_px':50,'small_iou':.7,'large_iou':.85}}
    a=[dict(annotation_uid='a',bbox=[0,0,100,100],label='person',seat='S3')]
    b=[dict(annotation_uid='b',bbox=[0,0,100,100],label='item',seat='S5'),
       dict(annotation_uid='c',bbox=[300,0,400,100],label='item',seat='floor')]
    rows=compare_boxes(a,b,t,'image.jpg')
    assert rows[0]['iou']==1 and {'label','seat'} <= set(rows[0]['differences'])
    assert rows[1]['kind']=='unmatched_right'
    assert 'not confirmed' in rows[1]['interpretation']


def test_pose_two_direction_thresholds_outside_state_only_and_seat_disagreement():
    t={'pose_visible_tol_px':5,'pose_occluded_tol_px':20}
    a=[dict(annotation_uid='a',label='person',seat='S3',points=[
        dict(id=1,state='visible',x=10.,y=10.),dict(id=2,state='outside',x=None,y=None)])]
    b=[dict(annotation_uid='b',label='person',seat='S5',points=[
        dict(id=1,state='occluded',x=20.,y=10.),dict(id=2,state='visible',x=100.,y=100.)])]
    skeletons, pts=compare_poses(a,b,t,'image.jpg')
    assert skeletons[0]['seat_differs'] and skeletons[0]['identity_requires_review']
    assert pts[0]['exceeds_left_tolerance'] is True and pts[0]['exceeds_right_tolerance'] is False
    assert pts[1]['state_differs'] and pts[1]['abs_dx'] is None and pts[1]['geometry_comparable'] is False


def test_pose_without_common_coordinates_is_not_force_matched():
    t={'pose_visible_tol_px':5,'pose_occluded_tol_px':20}
    a=[dict(annotation_uid='a',seat='S3',points=[dict(id=1,state='outside',x=None,y=None)])]
    rows, pts=compare_poses(a,a,t,'image.jpg')
    assert {r['kind'] for r in rows}=={'unmatched_left','unmatched_right'} and not pts


def test_workflow_waits_for_ha_then_writes_official_twenty_and_eight(tmp_path, monkeypatch):
    # Synthetic XML fixtures only in pytest's temporary directory. Run the real
    # normalize/check subprocesses; no CVAT, Downloads, or lab data mutations.
    import shutil
    from src import day22_before as runner
    downloads=tmp_path/'Downloads'; downloads.mkdir()
    shutil.copytree(ROOT/'config', tmp_path/'config')
    work=tmp_path/'work'; work.mkdir()
    n=[f'd22_wb{i:02d}.jpg' for i in range(1,21)]
    m=manifest(n)
    (work/'images.jsonl').write_text(''.join(json.dumps(v)+'\n' for v in m.values()), encoding='utf-8')
    for name,(_,kind,scope) in runner.SCOPES.items():
        if name.startswith('HA_'): continue
        fixture_xml(downloads,name,scope,pose=kind=='pose')
    independent=work/'independent'; independent.mkdir()
    for kind,scope in runner.HAI_SCOPES.items():
        fixture_xml(independent,kind+'.xml',scope,pose=kind=='pose')
    (independent/'SHA256SUMS.txt').write_text(''.join(sha256(independent/(k+'.xml'))+'  '+k+'.xml\n' for k in ['oms','pose']),encoding='utf-8')
    before={p:p.read_bytes() for p in list(downloads.glob('*.xml'))+list(independent.iterdir())}
    monkeypatch.setattr(runner,'ROOT',tmp_path)
    monkeypatch.setenv('PYTHONPATH',str(ROOT))
    monkeypatch.setattr('sys.argv',['day22_before.py','--downloads',str(downloads)])
    assert runner.main()==0
    assert not (tmp_path/'exports/before').exists()
    partial=work/'before_partial'
    assert len(ET.parse(partial/'oms.xml').getroot().findall('image'))==10
    assert len(ET.parse(partial/'pose.xml').getroot().findall('image'))==8
    partial_before={p:p.read_bytes() for p in partial.iterdir()}
    status=json.loads((tmp_path/'reports/before_intake/latest.json').read_text(encoding='utf-8'))
    assert not status['official_before_created'] and len(status['missing_oms_images'])==10
    fixture_xml(downloads,'HA_oms_before.xml',runner.SCOPES['HA_oms_before.xml'][2])
    assert runner.main()==0
    official=tmp_path/'exports/before'
    assert len(ET.parse(official/'oms.xml').getroot().findall('image'))==20
    assert len(ET.parse(official/'pose.xml').getroot().findall('image'))==8
    assert all(p.read_bytes()==v for p,v in before.items())
    assert all(p.read_bytes()==v for p,v in partial_before.items())
    assert ET.parse(official/'oms.xml').getroot().find('meta') is None
    status=json.loads((tmp_path/'reports/before_intake/latest.json').read_text(encoding='utf-8'))
    assert status['official_before_created'] and status['missing_file'] is None
    assert status['comparison_summary']['oms_waiting_for_ha']==[]
    report=tmp_path/status['run']
    comparison=json.loads((report/'comparison.json').read_text(encoding='utf-8'))
    assert len([p for p in comparison['boxes'] if p['left_member']=='HA'])==4
    # Complete AFTER intake must include HA in auditing, changes and checker,
    # while preserving all BEFORE sources and the independent seal.
    import sys
    from src import day22_after as after_runner
    monkeypatch.setattr(after_runner,'ROOT',tmp_path)
    monkeypatch.setattr(sys.modules[after_runner.official_check.__module__],'ROOT',tmp_path)
    for name in runner.SCOPES:
        shutil.copyfile(downloads/name,downloads/name.replace('_before','_after'))
    independent_after=independent/'after';independent_after.mkdir()
    for p in independent.glob('*'):
        if p.is_file():shutil.copyfile(p,independent_after/p.name)
    sealed={p:p.read_bytes() for p in [*official.glob('*.xml'),*independent.glob('*')] if p.is_file()}
    monkeypatch.setattr('sys.argv',['day22_after.py','--downloads',str(downloads)])
    after_runner.main()
    status=json.loads((tmp_path/'reports/rounds/latest.json').read_text(encoding='utf-8'))
    assert status['complete_primary_after'] and status['pending_files']==[]
    assert status['four_version_summary']['after']['oms_waiting_for_ha']==[]
    assert len(ET.parse(tmp_path/'exports/after/oms.xml').getroot().findall('image'))==20
    assert len(ET.parse(tmp_path/'exports/after/pose.xml').getroot().findall('image'))==8
    assert next(r for r in status['checker_summary'] if r['member']=='HA')['after_ERROR']==0
    assert any(r['member']=='HA' for r in status['change_summary'])
    assert all(p.read_bytes()==v for p,v in sealed.items())

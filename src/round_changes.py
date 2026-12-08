"""Exact XML changes and neutral four-version agreement transitions."""
import copy
from collections import Counter
from xml.etree import ElementTree as ET

from oms_lab.match import match_boxes
from compare_independent import candidate_pose_pairs, compare_available
from visual_qc import pose_pair


def rows_for(payload,kind,name):
    names={r['image_uid']:r['file_name'] for r in payload['images']}
    return [r for r in payload['boxes' if kind=='oms' else 'poses'] if names[r['image_uid']]==name]


def track(before,after,kind,thresholds):
    if kind=='oms':
        linked=match_boxes(before,after,float(thresholds['association_iou']))
        return [(x['gold'],x['pred']) for x in linked['matches']],linked['unmatched_gold'],linked['unmatched_pred']
    pairs,missing,added=candidate_pose_pairs(before,after)
    return [(a,b) for a,b,_,_ in pairs],missing,added


def raw_images(path):
    return {im.get('name'):im for im in ET.parse(path).getroot().findall('image')}


def exact_changes(before_path,after_path,before,after,kind,thresholds,member):
    raw_b,raw_a=raw_images(before_path),raw_images(after_path)
    output=[]; maps={}; summary=Counter()
    for name in sorted(set(raw_b)|set(raw_a)):
        bs,af=rows_for(before,kind,name),rows_for(after,kind,name)
        pairs,missing,added=track(bs,af,kind,thresholds)
        for side,items in [('unmatched_before',missing),('unmatched_after',added)]:
            for row in items:
                output.append(dict(member=member,file_name=name,kind=kind,event=side,annotation=row,
                    interpretation='Candidate removal/addition or movement beyond association threshold; identity not confirmed.'))
                summary[side]+=1
        for b,a in pairs:
            maps[(name,b['annotation_uid'])]=a
            def element(im,row):
                index=int(row['annotation_uid'].rsplit('-b' if kind=='oms' else '-p',1)[1])-1
                return im.findall('box' if kind=='oms' else 'skeleton')[index]
            rb,ra=element(raw_b[name],b),element(raw_a[name],a)
            def attrs(node):return {n.get('name'):n.text or '' for n in node.findall('attribute')}
            changes={}
            for key in set(rb.attrib)|set(ra.attrib):
                if rb.get(key)!=ra.get(key):changes['xml:'+key]={'before':rb.get(key),'after':ra.get(key)}
            ab,aa=attrs(rb),attrs(ra)
            for key in set(ab)|set(aa):
                if ab.get(key)!=aa.get(key):changes['attribute:'+key]={'before':ab.get(key),'after':aa.get(key)}
            if changes:
                summary['changed_boxes' if kind=='oms' else 'changed_skeleton_metadata']+=1
                output.append(dict(member=member,file_name=name,kind=kind,event='annotation_changed',
                    before_id=b['annotation_uid'],after_id=a['annotation_uid'],before_seat=b.get('seat'),after_seat=a.get('seat'),
                    identity='geometry candidate; reviewer must confirm',changes=changes,reason=None))
            point_changed=False
            if kind=='pose':
                pb={int(n.get('label')):n for n in rb.findall('points')};pa={int(n.get('label')):n for n in ra.findall('points')}
                for pid in sorted(set(pb)|set(pa)):
                    x,y=pb.get(pid),pa.get(pid)
                    diff={k:{'before':x.get(k) if x is not None else None,'after':y.get(k) if y is not None else None}
                          for k in sorted(set(x.attrib if x is not None else {})|set(y.attrib if y is not None else {}))
                          if (x.get(k) if x is not None else None)!=(y.get(k) if y is not None else None)}
                    if diff:
                        point_changed=True;summary['changed_keypoints']+=1
                        if 'points' in diff:summary['keypoint_coordinate_changes']+=1
                        if 'occluded' in diff or 'outside' in diff:summary['keypoint_flag_changes']+=1
                        output.append(dict(member=member,file_name=name,kind=kind,event='keypoint_changed',
                            before_id=b['annotation_uid'],after_id=a['annotation_uid'],seat_before=b.get('seat'),seat_after=a.get('seat'),
                            keypoint_id=pid,changes=diff,reason=None,
                            outside_coordinates_not_scored=True))
                if point_changed:summary['changed_skeletons']+=1
    return dict(member=member,kind=kind,summary=dict(summary),events=output),maps


def four_version(hb,ha,ib,ia,thresholds):
    before=compare_available(hb,ib,thresholds);after=compare_available(ha,ia,thresholds)
    point_rows=[];box_rows=[];warnings=[]
    for name in ['d22_wb08.jpg','d22_wb13.jpg','d22_wb20.jpg']:
        a,b=rows_for(hb,'pose',name),rows_for(ib,'pose',name)
        anchors,um1,um2=candidate_pose_pairs(a,b)
        ht,hm,ha_added=track(a,rows_for(ha,'pose',name),'pose',thresholds)
        it,im,ia_added=track(b,rows_for(ia,'pose',name),'pose',thresholds)
        hmap={x['annotation_uid']:y for x,y in ht};imap={x['annotation_uid']:y for x,y in it}
        if um1 or um2 or hm or im or ha_added or ia_added:
            warnings.append(dict(file_name=name,kind='identity_or_added_removed_skeleton_pending'))
        for h0,i0,cost,support in anchors:
            h1,i1=hmap.get(h0['annotation_uid']),imap.get(i0['annotation_uid'])
            if h1 is None or i1 is None:
                warnings.append(dict(file_name=name,kind='cannot_track_all_four_versions',hung_id=h0['annotation_uid'],hai_id=i0['annotation_uid']));continue
            initial=pose_pair(h0,i0,thresholds);final=pose_pair(h1,i1,thresholds)
            def identity_safe(x,y):
                return x.get('seat')==y.get('seat') and x.get('seat') in {'S3','S4','S5'}
            for p,q in zip(initial['points'],final['points']):
                hc=p['primary']!=q['primary'];ic=p['independent']!=q['independent']
                old=p['state_differs'] or bool(p['exceeds_primary']) or bool(p['exceeds_independent'])
                new=q['state_differs'] or bool(q['exceeds_primary']) or bool(q['exceeds_independent'])
                transition=('no_longer_detected' if old and not new else 'still_detected' if old and new else 'newly_detected' if new else 'not_flagged')
                point_rows.append(dict(file_name=name,seat_before=h0['seat'],seat_after_hung=h1['seat'],seat_after_hai=i1['seat'],
                    hung_before_id=h0['annotation_uid'],hai_before_id=i0['annotation_uid'],hung_after_id=h1['annotation_uid'],hai_after_id=i1['annotation_uid'],
                    keypoint_id=p['id'],hung_changed=hc,hai_changed=ic,
                    change_actor='both' if hc and ic else 'hung_only' if hc else 'hai_only' if ic else 'neither',
                    disagreement_before=bool(old),disagreement_after=bool(new),transition=transition,
                    before=p,after=q,identity_requires_confirmation=True,
                    seats_consistent=identity_safe(h0,i0) and identity_safe(h1,i1),adjudication=None,reason=None))
    name='d22_wb08.jpg'
    h0,i0=rows_for(hb,'oms',name),rows_for(ib,'oms',name)
    hg,_,_=track(h0,rows_for(ha,'oms',name),'oms',thresholds);ig,_,_=track(i0,rows_for(ia,'oms',name),'oms',thresholds)
    hm={a['annotation_uid']:b for a,b in hg};im={a['annotation_uid']:b for a,b in ig}
    initial=match_boxes(h0,i0,float(thresholds['association_iou']))
    for pair in initial['matches']:
        h,i=pair['gold'],pair['pred'];x,y=hm.get(h['annotation_uid']),im.get(i['annotation_uid'])
        if x is None or y is None:continue
        for field in ['bbox','label','seat','age','belt','can_review','occluded']:
            old=h.get(field)!=i.get(field);new=x.get(field)!=y.get(field)
            box_rows.append(dict(file_name=name,hung_id=h['annotation_uid'],hai_id=i['annotation_uid'],field=field,
                hung_before=h.get(field),hung_after=x.get(field),hai_before=i.get(field),hai_after=y.get(field),
                hung_changed=h.get(field)!=x.get(field),hai_changed=i.get(field)!=y.get(field),
                disagreement_before=old,disagreement_after=new,
                transition='no_longer_detected' if old and not new else 'still_detected' if old and new else 'newly_detected' if new else 'not_flagged',adjudication=None))
    summary=dict(before=before['summary'],after=after['summary'],
        keypoint_change_actors=dict(Counter(r['change_actor'] for r in point_rows)),
        keypoint_transitions=dict(Counter(r['transition'] for r in point_rows)),
        box_field_transitions=dict(Counter(r['transition'] for r in box_rows)),
        identity_candidate_count=len({(r['file_name'],r['hung_before_id'],r['hai_before_id']) for r in point_rows}),
        reasons_not_inferred=True,agreement_is_not_accuracy=True)
    return dict(summary=summary,before=before,after=after,keypoints=point_rows,box_fields=box_rows,identity_warnings=warnings)

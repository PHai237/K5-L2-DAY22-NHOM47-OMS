"""Neutral annotation disagreements. Neither input is treated as gold."""
from __future__ import annotations

from collections import Counter
from statistics import mean

from oms_lab.match import match_boxes
from oms_lab.pose_score import score_pose
from oms_lab.schema import iou_pass_threshold


def compare_boxes(left, right, thresholds, file_name, left_member='HUNG', right_member='HAI'):
    # Official function's historical gold/pred keys are mapped to neutral sides here.
    paired = match_boxes(left, right, min_iou=float(thresholds['association_iou']))
    rows = []
    for p in paired['matches']:
        a, b = p['gold'], p['pred']
        fields = ['label', 'seat', 'age', 'belt', 'can_review', 'occluded']
        differences = [f for f in fields if a.get(f) != b.get(f)]
        ta = iou_pass_threshold(a['bbox'], thresholds)
        tb = iou_pass_threshold(b['bbox'], thresholds)
        below_left = ta is not None and p['iou'] + 1e-9 < ta
        below_right = tb is not None and p['iou'] + 1e-9 < tb
        if below_left or below_right:
            differences.append('iou_below_directional_threshold')
        if a['bbox'] != b['bbox']:
            differences.append('bbox_coordinates')
        rows.append(dict(file_name=file_name, kind='matched', left_member=left_member, right_member=right_member,
            left_id=a['annotation_uid'], right_id=b['annotation_uid'], iou=p['iou'],
            threshold_using_left_size=ta, threshold_using_right_size=tb,
            below_left_size_threshold=below_left, below_right_size_threshold=below_right,
            differences=differences, left_values={f: a.get(f) for f in fields},
            right_values={f: b.get(f) for f in fields}, left_bbox=a['bbox'], right_bbox=b['bbox']))
    for side, key in [('left', 'unmatched_gold'), ('right', 'unmatched_pred')]:
        for row in paired[key]:
            rows.append(dict(file_name=file_name, kind='unmatched_' + side,
                             left_member=left_member, right_member=right_member,
                             annotation=row, differences=['unmatched_box'],
                             interpretation='Unmatched between annotators; not confirmed missing/extra ground truth.'))
    return rows


def candidate_pose_pairs(left, right):
    """Geometry-only, deterministic greedy candidates; repo supplies no pose matcher.

    No seat gate: seat disagreements must remain discoverable. No invented
    acceptance cutoff. Candidate identity must be verified by a reviewer.
    """
    candidates = []
    for i, a in enumerate(left):
        ap = {p['id']: p for p in a['points'] if p['state'] != 'outside' and p.get('x') is not None}
        for j, b in enumerate(right):
            bp = {p['id']: p for p in b['points'] if p['state'] != 'outside' and p.get('x') is not None}
            common = sorted(set(ap) & set(bp))
            if common:
                distance = mean(max(abs(ap[k]['x']-bp[k]['x']), abs(ap[k]['y']-bp[k]['y'])) for k in common)
                candidates.append((distance, a['annotation_uid'], b['annotation_uid'], i, j, len(common)))
    used_left, used_right, pairs = set(), set(), []
    for distance, _, _, i, j, support in sorted(candidates):
        if i not in used_left and j not in used_right:
            used_left.add(i)
            used_right.add(j)
            pairs.append((left[i], right[j], distance, support))
    return pairs, [a for i, a in enumerate(left) if i not in used_left], [b for i, b in enumerate(right) if i not in used_right]


def compare_poses(left, right, thresholds, file_name):
    pairs, unleft, unright = candidate_pose_pairs(left, right)
    skeleton_rows, point_rows = [], []
    for a, b, cost, support in pairs:
        identity = dict(file_name=file_name, left_member='HUNG', right_member='HAI',
                        left_id=a['annotation_uid'], right_id=b['annotation_uid'])
        ap = {p['id']: p for p in a['points']}
        bp = {p['id']: p for p in b['points']}
        per_pair = []
        for pid in sorted(set(ap) | set(bp)):
            g, p = ap.get(pid), bp.get(pid)
            row = dict(**identity, keypoint_id=pid, left_state=g.get('state') if g else None,
                       right_state=p.get('state') if p else None,
                       left_x=g.get('x') if g else None, left_y=g.get('y') if g else None,
                       right_x=p.get('x') if p else None, right_y=p.get('y') if p else None)
            both_coordinates = bool(g and p and g['state'] != 'outside' and p['state'] != 'outside'
                                    and g.get('x') is not None and p.get('x') is not None)
            dx = abs(g['x'] - p['x']) if both_coordinates else None
            dy = abs(g['y'] - p['y']) if both_coordinates else None
            def tolerance(point):
                if not point or point['state'] == 'outside':
                    return None
                return thresholds['pose_visible_tol_px'] if point['state'] == 'visible' else thresholds['pose_occluded_tol_px']
            lt, rt = tolerance(g), tolerance(p)
            row.update(abs_dx=dx, abs_dy=dy, geometry_comparable=both_coordinates,
                       tolerance_using_left_state=lt, tolerance_using_right_state=rt,
                       exceeds_left_tolerance=(max(dx, dy) > lt if both_coordinates else None),
                       exceeds_right_tolerance=(max(dx, dy) > rt if both_coordinates else None),
                       state_differs=row['left_state'] != row['right_state'],
                       coordinates_differ=(dx > 0 or dy > 0) if both_coordinates else None)
            row['needs_review'] = row['state_differs'] or bool(row['exceeds_left_tolerance']) or bool(row['exceeds_right_tolerance'])
            per_pair.append(row)
        point_rows.extend(per_pair)
        skeleton_rows.append(dict(**identity, kind='candidate_pair', identity_requires_review=True,
            pairing_method='greedy mean Chebyshev distance on shared non-outside IDs, no seat gate or acceptance cutoff',
            pairing_mean_distance_px=cost, pairing_shared_ids=support,
            left_seat=a.get('seat'), right_seat=b.get('seat'), seat_differs=a.get('seat') != b.get('seat'),
            label_differs=a.get('label') != b.get('label'),
            state_differences=sum(p['state_differs'] for p in per_pair),
            points_exceeding_either_tolerance=sum(bool(p['exceeds_left_tolerance']) or bool(p['exceeds_right_tolerance']) for p in per_pair),
            points_with_coordinate_differences=sum(p['coordinates_differ'] is True for p in per_pair),
            # Official scorer is directional. Retain both directions and supports.
            score_using_left_states=score_pose(a['points'], b['points'], thresholds),
            score_using_right_states=score_pose(b['points'], a['points'], thresholds)))
    for side, rows in [('left', unleft), ('right', unright)]:
        for row in rows:
            skeleton_rows.append(dict(file_name=file_name, kind='unmatched_' + side, annotation=row,
                                      identity_requires_review=True))
    return skeleton_rows, point_rows


def compare_available(left_payload, right_payload, thresholds, ha_payload=None):
    left_names = {r['image_uid']: r['file_name'] for r in left_payload['images']}
    right_names = {r['image_uid']: r['file_name'] for r in right_payload['images']}
    box_rows, skeleton_rows, point_rows = [], [], []
    for name in ['d22_wb08.jpg']:
        a = [r for r in left_payload['boxes'] if left_names[r['image_uid']] == name]
        b = [r for r in right_payload['boxes'] if right_names[r['image_uid']] == name]
        box_rows.extend(compare_boxes(a, b, thresholds, name))
    waiting = ['d22_wb11.jpg', 'd22_wb13.jpg', 'd22_wb15.jpg', 'd22_wb17.jpg']
    if ha_payload is not None:
        ha_names = {r['image_uid']: r['file_name'] for r in ha_payload['images']}
        for name in waiting:
            a = [r for r in ha_payload['boxes'] if ha_names[r['image_uid']] == name]
            b = [r for r in right_payload['boxes'] if right_names[r['image_uid']] == name]
            box_rows.extend(compare_boxes(a, b, thresholds, name, left_member='HA'))
        waiting = []
    for name in ['d22_wb08.jpg', 'd22_wb13.jpg', 'd22_wb20.jpg']:
        a = [r for r in left_payload['poses'] if left_names[r['image_uid']] == name]
        b = [r for r in right_payload['poses'] if right_names[r['image_uid']] == name]
        sk, pts = compare_poses(a, b, thresholds, name)
        skeleton_rows.extend(sk)
        point_rows.extend(pts)
    summary = dict(box_pairs=sum(r['kind'] == 'matched' for r in box_rows),
        unmatched_boxes=sum(r['kind'] != 'matched' for r in box_rows),
        box_difference_fields=dict(Counter(f for r in box_rows for f in r['differences'])),
        candidate_skeleton_pairs=sum(r['kind'] == 'candidate_pair' for r in skeleton_rows),
        unmatched_skeletons=sum(r['kind'] != 'candidate_pair' for r in skeleton_rows),
        compared_keypoint_ids=len(point_rows),
        point_state_disagreements=sum(r['state_differs'] for r in point_rows),
        point_coordinate_differences=sum(r['coordinates_differ'] is True for r in point_rows),
        points_exceeding_either_tolerance=sum(bool(r['exceeds_left_tolerance']) or bool(r['exceeds_right_tolerance']) for r in point_rows),
        points_needing_review=sum(r['needs_review'] for r in point_rows),
        oms_waiting_for_ha=waiting,
        neither_side_is_gold=True, confirmed_label_errors=None)
    return dict(summary=summary, boxes=box_rows, skeletons=skeleton_rows, keypoints=point_rows)

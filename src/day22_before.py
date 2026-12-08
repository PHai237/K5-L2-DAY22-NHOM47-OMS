r"""Collect, audit, merge and compare Day22 group 47 BEFORE XML, sequentially.

Run from the repository: .venv\Scripts\python.exe src/day22_before.py
Never writes CVAT annotations, source XML, or an existing differing merge.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from xml.etree.ElementTree import ParseError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml
from defusedxml.common import DefusedXmlException
from merge_cvat import audit_xml, build_merge, manifest_by_name, preflight_output, sha256, write_new_or_identical
from compare_independent import compare_available
from oms_lab.normalize import normalize_xml, read_jsonl


def names(ids):
    return [f'd22_wb{i:02d}.jpg' for i in ids]


SCOPES = {
    'DUONG_oms_before.xml': ('DUONG', 'oms', names(range(1, 6))),
    'DUONG_pose_before.xml': ('DUONG', 'pose', names([1, 3, 4, 5])),
    'HUNG_oms_before.xml': ('HUNG', 'oms', names(range(6, 11))),
    'HUNG_pose_before.xml': ('HUNG', 'pose', names([8, 9, 13, 20])),
    'HA_oms_before.xml': ('HA', 'oms', names(range(11, 21))),
}
HAI_SCOPES = {'oms': names([8, 11, 13, 15, 17]), 'pose': names([8, 13, 20])}


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def csv_dump(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row)) or ['status']
    with path.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v for k, v in row.items()})


def verify_hai():
    folder = ROOT / 'work/independent'
    expected = {}
    for line in (folder / 'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
        sha, name = line.split(maxsplit=1)
        if name not in {'oms.xml', 'pose.xml'} or name in expected:
            raise ValueError('Unexpected independent seal entry')
        expected[name] = sha
        if sha256(folder / name) != sha:
            raise ValueError('Independent seal mismatch: ' + name)
    if set(expected) != {'oms.xml', 'pose.xml'}:
        raise ValueError('Incomplete independent seal')
    return expected


def intake(downloads, inbox):
    records = []
    for name in SCOPES:
        source, target = downloads / name, inbox / name
        if not source.is_file() and not target.is_file():
            if name.startswith('HA_'):
                continue
            raise FileNotFoundError('Required input not received: ' + name)
        if source.is_file():
            before = sha256(source)
            if target.exists() and sha256(target) != before:
                raise FileExistsError('Inbox source differs; preserve old receipt and choose a new version explicitly: ' + name)
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open('xb') as f:
                    f.write(source.read_bytes())
                shutil.copystat(source, target)
            if sha256(source) != before or sha256(target) != before:
                raise ValueError('Source/copy SHA mismatch: ' + name)
        else:
            before = sha256(target)
        records.append(dict(file=name, source=str(source), copy=str(target.relative_to(ROOT)),
            sha256=before, bytes=target.stat().st_size, original_available=source.is_file()))
    return records


def official_check(source, key, run, commands):
    norm = ROOT / 'work/before_runs' / run.name / key
    report = run / 'checker' / key
    args = [sys.executable, '-m', 'oms_lab', 'normalize', '--input', str(source),
            '--manifest', 'work/images.jsonl', '--out', str(norm)]
    p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
    commands.append(dict(argv=args, exit_code=p.returncode, stdout=p.stdout, stderr=p.stderr))
    if p.returncode:
        return dict(key=key, normalize_exit=p.returncode, checker_not_run=True)
    args = [sys.executable, '-m', 'oms_lab', 'check', '--input', str(norm), '--out', str(report),
            '--config', 'config/lab.yaml', '--fail-on-confirmed-errors']
    p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, encoding='utf-8')
    commands.append(dict(argv=args, exit_code=p.returncode, stdout=p.stdout, stderr=p.stderr))
    if p.returncode not in {0, 5}:
        raise RuntimeError('Official checker failed to execute: ' + p.stderr)
    with (report / 'issues.csv').open(encoding='utf-8', newline='') as f:
        issues = list(csv.DictReader(f))
    result = dict(key=key, normalize_exit=0, checker_exit=p.returncode,
                  **json.loads((report / 'summary.json').read_text(encoding='utf-8')),
                  issues=issues, normalized=str(norm.relative_to(ROOT)), report=str(report.relative_to(ROOT)))
    print(key, {k: result[k] for k in ['n_images', 'n_boxes', 'n_poses', 'n_error', 'n_review']}, flush=True)
    return result


def payload(paths, manifest):
    out = {'images': [], 'boxes': [], 'poses': []}
    for path in paths:
        p = normalize_xml(path, manifest)
        for field in out:
            out[field].extend(p[field])
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--downloads', type=Path, default=Path.home() / 'Downloads')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    run = ROOT / 'reports/before_intake' / stamp
    run.mkdir(parents=True, exist_ok=False)
    seal = verify_hai()
    inbox = ROOT / 'work/inbox/before'
    receipts = intake(args.downloads, inbox)
    dump(run / 'receipt.json', receipts)
    (run / 'SHA256SUMS.txt').write_text(''.join(r['sha256']+'  '+r['file']+'\n' for r in receipts), encoding='utf-8')
    manifest = manifest_by_name(ROOT / 'work/images.jsonl')
    sources = [inbox / r['file'] for r in receipts]
    audits, checks, commands, all_issues, per_image, manual = [], [], [], [], [], []
    audit_failed = False
    for source in sources + [ROOT / 'work/independent' / (k + '.xml') for k in HAI_SCOPES]:
        if source.parent.name == 'independent':
            kind = source.stem
            member, scope, key = 'HAI', HAI_SCOPES[kind], 'HAI_' + kind
        else:
            member, kind, scope = SCOPES[source.name]
            key = source.stem
        try:
            _, audit = audit_xml(source, kind, scope, manifest)
            audit.update(member=member)
            audits.append(audit)
        except (ValueError, KeyError, TypeError, ParseError, DefusedXmlException) as exc:
            audit_failed = True
            audits.append(dict(source=str(source), member=member, annotation_schema_valid=False, error=str(exc)))
        result = official_check(source, key, run, commands)
        result.update(member=member, kind=kind)
        checks.append(result)
        for issue in result.get('issues', []):
            all_issues.append(dict(member=member, source_file=source.name, kind=kind, **issue))
        if not result.get('checker_not_run'):
            norm = ROOT / result['normalized']
            boxes, poses = read_jsonl(norm/'boxes.jsonl'), read_jsonl(norm/'poses.jsonl')
            for image in read_jsonl(norm/'images.jsonl'):
                found = [i for i in result['issues'] if i['file_name'] == image['file_name']]
                bs = [b for b in boxes if b['image_uid'] == image['image_uid']]
                ps = [p for p in poses if p['image_uid'] == image['image_uid']]
                per_image.append(dict(member=member, kind=kind, source_file=source.name,
                    file_name=image['file_name'], boxes=len(bs), skeletons=len(ps),
                    ERROR=sum(i['severity']=='ERROR' for i in found), REVIEW=sum(i['severity']=='REVIEW' for i in found)))
                seats = Counter(p['seat'] for p in ps)
                for seat, count in seats.items():
                    if count > 1:
                        manual.append(dict(category='visual_pose_identity', member=member, file_name=image['file_name'],
                            observed=f'{count} skeletons share seat={seat}', manual_check='Đối chiếu người và seat với ảnh/OMS; checker pose không phát hiện trùng seat.', status='pending'))
                for b in bs:
                    if b.get('belt') == 'unknown':
                        manual.append(dict(category='visual_belt', member=member, file_name=image['file_name'],
                            annotation_uid=b['annotation_uid'], observed=f"belt=unknown, seat={b['seat']}",
                            manual_check='Xem vùng vai–hông; giữ unknown nếu thiếu căn cứ. Không tự suy dây đã cài.', status='pending'))
    dump(run / 'source-audits.json', audits)
    dump(run / 'member-checks.json', checks)
    member_summary = []
    for member in sorted({c['member'] for c in checks}):
        entries = [c for c in checks if c['member'] == member]
        member_summary.append(dict(member=member,
            unique_images=len({r['file_name'] for r in per_image if r['member'] == member}),
            boxes=sum(c.get('n_boxes', 0) for c in entries), skeletons=sum(c.get('n_poses', 0) for c in entries),
            ERROR=sum(c.get('n_error', 0) for c in entries), REVIEW=sum(c.get('n_review', 0) for c in entries),
            normalization_failures=sum(c.get('checker_not_run', False) for c in entries),
            supplemental_source_audit_failures=sum(a['member']==member and not a['annotation_schema_valid'] for a in audits)))
    csv_dump(run / 'member-summary.csv', member_summary)
    csv_dump(run / 'issues-by-member.csv', all_issues)
    csv_dump(run / 'per-member-image.csv', per_image)
    for issue in all_issues:
        manual.append(dict(category='ERROR_schema_or_geometry' if issue['severity']=='ERROR' else 'REVIEW_checker',
            member=issue['member'], file_name=issue['file_name'], annotation_uid=issue['annotation_uids'],
            observed=issue['rule_id'] + ': ' + issue['description'],
            manual_check='Đối chiếu nguồn và ảnh; đây chưa phải kết luận từ gold. Không sửa bản BEFORE đã nhận.', status='pending'))
    complete = any(r['file'] == 'HA_oms_before.xml' for r in receipts)
    missing = [] if complete else names(range(11, 21))
    manual.append(dict(category='data_not_received' if missing else 'visual_coverage', member='HA',
        file_name=missing, observed='Chưa nhận HA_oms_before.xml' if missing else 'Đã nhận XML Hạ',
        manual_check='Thiếu dữ liệu nhận vào không đồng nghĩa bỏ sót annotation trên ảnh.', status='pending' if missing else 'received'))
    merge_status = {}
    if not audit_failed:
        targets = ROOT / ('exports/before' if complete else 'work/before_partial')
        built = []
        for kind, required in [('oms', names(range(1, 21))), ('pose', names([1,3,4,5,8,9,13,20]))]:
            selected = [(s, SCOPES[s.name][2]) for s in sources if SCOPES[s.name][1] == kind]
            data, info = build_merge(selected, kind, manifest, required, partial=not complete)
            out = targets / (kind + '.xml')
            preflight_output(out, data, sources)
            built.append((out, data, info))
        # Both outputs validated before any official/partial output is written.
        for out, data, info in built:
            write_new_or_identical(out, data, sources)
            merge_status[out.stem] = dict(path=str(out.relative_to(ROOT)), sha256=sha256(out), **info)
        merge_check = official_check(targets, 'MERGED', run, commands)
    else:
        merge_check = dict(blocked=True, reason='Input XML audit failed; see source-audits.json')
    thresholds = yaml.safe_load((ROOT/'config/thresholds.yaml').read_text(encoding='utf-8'))
    comparison_ready = all(a['annotation_schema_valid'] for a in audits if a['member'] in {'HUNG', 'HAI'})
    if comparison_ready:
        ha = payload([inbox/'HA_oms_before.xml'], manifest) if complete and all(a['annotation_schema_valid'] for a in audits if a['member']=='HA') else None
        comparison = compare_available(payload([inbox/'HUNG_oms_before.xml', inbox/'HUNG_pose_before.xml'], manifest),
            payload([ROOT/'work/independent/oms.xml', ROOT/'work/independent/pose.xml'], manifest), thresholds, ha_payload=ha)
    else:
        comparison = dict(summary={'blocked': True, 'reason': 'HUNG/HAI input audit failed'}, boxes=[], skeletons=[], keypoints=[])
    dump(run / 'comparison.json', comparison)
    csv_dump(run / 'box-comparison.csv', comparison['boxes'])
    csv_dump(run / 'skeleton-comparison.csv', comparison['skeletons'])
    csv_dump(run / 'keypoint-comparison.csv', comparison['keypoints'])
    csv_dump(run / 'keypoint-disagreements.csv', [p for p in comparison['keypoints'] if p['needs_review']])
    for pair in comparison['boxes']:
        if pair['differences']:
            manual.append(dict(category='annotation_difference_box', member=pair.get('left_member', 'HUNG')+'/HAI', file_name=pair['file_name'],
                observed=pair, manual_check='Đối chiếu ảnh để quyết định; IoU dưới/vượt ngưỡng không chọn bên đúng. Hai bên không phải gold.', status='pending'))
    for pair in comparison['skeletons']:
        manual.append(dict(category='annotation_difference_pose_candidate', member='HUNG/HAI', file_name=pair['file_name'],
            observed=pair, manual_check='Xác nhận đúng cặp người trước khi đọc bất đồng keypoints; xem keypoint-comparison.csv và bản lọc. Không tự chọn nhãn đúng.', status='pending'))
    manual.append(dict(category='visual_coverage_and_provenance', member='DUONG/HUNG', file_name='all received images',
        observed='Checker chỉ kiểm cấu trúc/luật; source=auto không chứng minh đã hoặc chưa review.',
        manual_check='Tự xem ảnh để kiểm người/ghế trẻ trống/item bị thiếu, seat theo hông, age, belt, biên box và occluded. Xác nhận với người gán về review prelabel.', status='pending'))
    csv_dump(run / 'manual-review.csv', manual)
    dump(run / 'commands.json', commands)
    if verify_hai() != seal:
        raise ValueError('Independent hashes changed during run')
    for receipt in receipts:
        if sha256(ROOT / receipt['copy']) != receipt['sha256']:
            raise ValueError('Inbox source changed during run')
        original = Path(receipt['source'])
        if receipt['original_available'] and sha256(original) != receipt['sha256']:
            raise ValueError('Download original changed during run')
    status = dict(run=str(run.relative_to(ROOT)), all_five_before_received=complete,
        official_before_created=complete and not audit_failed, missing_file=None if complete else 'HA_oms_before.xml',
        missing_oms_images=missing, inputs_verified_unchanged=True, hai_seal=seal,
        merge=merge_status, merged_checker=merge_check, comparison_summary=comparison['summary'])
    dump(run / 'status.json', status)
    dump(ROOT / 'reports/before_intake/latest.json', status)
    lines = ['Day22 OMS nhóm 47 — BEFORE intake và đối chiếu độc lập.',
        'Đã copy XML, giữ nguyên file Downloads/inbox và seal Hải. Nguồn không bị chỉnh annotation.',
        'Đủ 5 file BEFORE: ' + str(complete) + '. Thiếu: ' + str(status['missing_file']),
        'Đầu ra merge: ' + json.dumps({k:v['path'] for k,v in merge_status.items()}, ensure_ascii=False),
        'Mỗi XML đã kiểm đúng scope, tên/kích thước manifest, schema annotation. Xem metadata_notes trong source-audits.json khi metadata gốc đã bị bỏ hoặc khác cấu hình.',
        'Checker chính thức theo file/thành viên:']
    lines.extend(f"{c['key']}: ERROR={c.get('n_error')}, REVIEW={c.get('n_review')}, boxes={c.get('n_boxes')}, poses={c.get('n_poses')}" for c in checks)
    lines.extend(['So sánh Hùng/Hạ khi đã nhận (trái) và Hải (phải); không bên nào là gold. ' + json.dumps(comparison['summary'], ensure_ascii=False),
        'Box: dùng oms_lab.match.match_boxes, association IoU=0.5; ngưỡng 0.70/0.85 theo kích thước từng bên được báo hai chiều, dưới 20 px là N/A. Không tính tỷ lệ lỗi đối với gold hoặc quyết định Release/Hold/Rework.',
        'Pose: repo không có thuật toán ghép skeleton. Công cụ chỉ đề xuất cặp bằng khoảng cách hình học trung bình trên các ID cùng có tọa độ, không dùng seat để che bất đồng. Người review cần xác nhận cặp.',
        'Dùng score_pose chính thức hai chiều với ±5 px visible, ±20 px occluded theo từng trục. Điểm outside chỉ so trạng thái, không chấm tọa độ. Có đủ từng keypoint trong keypoint-comparison.csv; bản lọc cần review nằm ở keypoint-disagreements.csv.',
        'Các ảnh OMS còn chờ Hạ: ' + json.dumps(comparison['summary'].get('oms_waiting_for_ha', [])) + '. Thiếu OMS trên wb20 của Hải là ngoài phạm vi, không phải lỗi.',
        'Cần đối chiếu ảnh: mọi person/ghế trẻ/item, seat theo hông, age, belt, biên box, occluded, vị trí và trạng thái pose. source=auto trong XML không chứng minh người gán đã hoặc chưa review; cần xác nhận từ người gán.',
        'Checker không phát hiện mọi lỗi thị giác. Không tự điền QC/review verdict; tất cả mục manual-review.csv vẫn chờ người kiểm.',
        'Khi Hạ gửi HA_oms_before.xml vào Downloads, chạy lại: .\\.venv\\Scripts\\python.exe src/day22_before.py',
        'Nếu output đã tồn tại khác nội dung, script dừng và giữ nguyên; không dùng overwrite. Chạy lại cùng input chỉ xác minh output giống hệt.',
        'Tệp báo cáo: source-audits.json, member-checks.json, member-summary.csv, issues-by-member.csv, per-member-image.csv, manual-review.csv, comparison.json, box-comparison.csv, skeleton-comparison.csv, keypoint-comparison.csv, commands.json và checker/*/issues.csv.',
        'Không thay đổi checker/guideline, CVAT hoặc Docker/WSL. Không push GitHub.'])
    (run/'handoff.txt').write_text('\n\n'.join(lines)+'\n', encoding='utf-8')
    print(json.dumps({k: status[k] for k in ['run', 'all_five_before_received', 'official_before_created',
                      'missing_file', 'inputs_verified_unchanged', 'comparison_summary']}, ensure_ascii=False, indent=2), flush=True)
    return 2 if audit_failed else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2)

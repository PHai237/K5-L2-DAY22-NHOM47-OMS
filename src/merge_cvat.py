"""Lossless annotation-tree merge for CVAT images XML; no label correction."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from xml.etree import ElementTree as ET

from defusedxml import ElementTree as SafeET

ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def manifest_by_name(path: Path) -> dict:
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]
    names = [row['file_name'] for row in rows]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate file_name in manifest')
    return dict(zip(names, rows))


def boolean(value):
    from oms_lab.schema import parse_bool
    return parse_bool(value)


def attributes(node):
    nodes = node.findall('attribute')
    names = [x.get('name') for x in nodes]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate annotation attribute')
    return {x.get('name'): x.text or '' for x in nodes}


def numbers(values, count):
    if len(values) != count or not all(math.isfinite(float(v)) for v in values):
        raise ValueError('Invalid/non-finite coordinate vector')


def validate_attributes(node, label):
    actual = attributes(node)
    specs = {a['name']: a for a in label.get('attributes', [])}
    if set(actual) != set(specs):
        raise ValueError(f"{label['name']}: attributes {sorted(actual)} != {sorted(specs)}")
    for name, value in actual.items():
        spec = specs[name]
        if spec['input_type'] == 'checkbox':
            boolean(value)
        elif value not in spec['values']:
            raise ValueError(f'{name}: invalid enum {value!r}')


def audit_xml(path: Path, kind: str, expected: list[str], manifest: dict, configs: list | None = None):
    raw = path.read_bytes()
    root = SafeET.fromstring(raw, forbid_dtd=True)
    if root.tag != 'annotations' or root.findtext('version') != '1.1':
        raise ValueError('Requires CVAT for images XML version 1.1')
    if any(n.tag not in {'version', 'meta', 'image'} for n in root):
        raise ValueError('Unsupported top-level annotation (tracks/video are not images)')
    images = root.findall('image')
    names = [im.get('name') for im in images]
    if len(set(names)) != len(names):
        raise ValueError('Duplicate image name in ' + str(path))
    if set(names) != set(expected):
        raise ValueError(f'{path.name}: missing={sorted(set(expected)-set(names))}, out_of_scope={sorted(set(names)-set(expected))}')
    if configs is None:
        configs = json.loads((ROOT / f'config/cvat_{kind}_labels.json').read_text(encoding='utf-8'))
    labels = {l['name']: l for l in configs}
    image_rows = []
    for im in images:
        name = im.get('name')
        if name not in manifest:
            raise ValueError('Image not in manifest: ' + name)
        if (int(im.get('width')), int(im.get('height'))) != (manifest[name]['width'], manifest[name]['height']):
            raise ValueError('Image dimensions differ from manifest: ' + name)
        for shape in im:
            expected_tag = 'box' if kind == 'oms' else 'skeleton'
            if shape.tag != expected_tag or shape.get('label') not in labels:
                raise ValueError(f'{name}: invalid {kind} shape {shape.tag}/{shape.get("label")}')
            label = labels[shape.get('label')]
            validate_attributes(shape, label)
            if 'group_id' in shape.attrib and int(shape.get('group_id')) < 0:
                raise ValueError('Negative group_id')
            if 'occluded' in shape.attrib:
                boolean(shape.get('occluded'))
            if 'outside' in shape.attrib:
                boolean(shape.get('outside'))
            if kind == 'oms':
                boolean(shape.get('occluded'))
                numbers([shape.get(k) for k in ['xtl', 'ytl', 'xbr', 'ybr']], 4)
                if any(n.tag != 'attribute' for n in shape):
                    raise ValueError('Unexpected box children')
            else:
                points = shape.findall('points')
                if sorted(int(p.get('label')) for p in points) != list(range(1, 18)):
                    raise ValueError('Skeleton requires each ID 1..17 exactly once')
                if any(n.tag not in {'attribute', 'points'} for n in shape):
                    raise ValueError('Unexpected skeleton children')
                for p in points:
                    boolean(p.get('outside'))
                    boolean(p.get('occluded'))
                    numbers((p.get('points') or '').split(','), 2)
                    if list(p):
                        raise ValueError('Unexpected point attributes/children')
        image_rows.append(dict(file_name=name, width=int(im.get('width')), height=int(im.get('height')),
                               boxes=len(im.findall('box')), skeletons=len(im.findall('skeleton'))))
    metadata = root.findall('./meta/task/labels/label')
    notes = []
    if not metadata:
        notes.append('Metadata labels absent; annotation schema validated against repository config, original CVAT label editor not verifiable.')
    else:
        definitions = {n.findtext('name'): n for n in metadata}
        for label in configs:
            node = definitions.get(label['name'])
            if node is None:
                notes.append('Missing metadata definition: ' + label['name'])
                continue
            if node.findtext('type') != label['type']:
                notes.append('Metadata label type differs: ' + label['name'])
            attrs = {n.findtext('name'): n for n in node.findall('./attributes/attribute')}
            if set(attrs) != {a['name'] for a in label.get('attributes', [])}:
                notes.append('Metadata attribute names differ: ' + label['name'])
            for a in label.get('attributes', []):
                if a['name'] not in attrs:
                    continue
                n = attrs[a['name']]
                if (n.findtext('input_type') != a['input_type'] or
                    (n.findtext('values') or '').splitlines() != a['values'] or
                    n.findtext('default_value') != a['default_value'] or
                    boolean(n.findtext('mutable')) != a['mutable']):
                    notes.append('Metadata attribute definition differs: ' + label['name'] + '/' + a['name'])
            if label.get('svg') and node.findtext('svg') != label['svg']:
                notes.append('Metadata skeleton SVG differs; inspect label/keypoint mapping manually.')
            if label.get('sublabels'):
                if {n.findtext('name') for n in metadata if n.findtext('parent') == label['name']} != {str(i) for i in range(1, 18)}:
                    notes.append('Metadata skeleton sublabels differ.')
    return images, dict(source=str(path), sha256=hashlib.sha256(raw).hexdigest(), kind=kind,
                        image_count=len(images), images=image_rows, annotation_schema_valid=True,
                        metadata_present=bool(root.findall('meta')), metadata_notes=notes)


def semantic(node, ignore_image_id=False):
    """Annotation content invariant, including lexical coordinates and group_id."""
    attrs = dict(node.attrib)
    if ignore_image_id and node.tag == 'image':
        attrs.pop('id', None)
    return (node.tag, sorted(attrs.items()), (node.text or '').strip(),
            tuple(semantic(child) for child in node))


def build_merge(sources: list[tuple[Path, list[str]]], kind: str, manifest: dict,
                expected: list[str], *, partial=False, configs=None):
    by_name = {}
    audits = []
    for path, scope in sources:
        images, audit = audit_xml(path, kind, scope, manifest, configs)
        audits.append(audit)
        for image in images:
            name = image.get('name')
            if name in by_name:
                raise ValueError('Duplicate image across exports: ' + name)
            by_name[name] = image
    missing = sorted(set(expected) - set(by_name))
    extra = sorted(set(by_name) - set(expected))
    if extra or (missing and not partial):
        raise ValueError(f'Merge coverage: missing={missing}, out_of_scope={extra}')
    order = {name: index for index, name in enumerate(manifest)}
    root = ET.Element('annotations')
    ET.SubElement(root, 'version').text = '1.1'
    for index, name in enumerate(sorted(by_name, key=order.__getitem__)):
        image = copy.deepcopy(by_name[name])
        image.set('id', str(index))
        if semantic(image, True) != semantic(by_name[name], True):
            raise ValueError('Annotation invariant violated')
        root.append(image)
    raw = ET.tostring(root, encoding='utf-8', xml_declaration=True)
    for audit in audits:
        if sha256(Path(audit['source'])) != audit['sha256']:
            raise ValueError('Source changed while merging')
    return raw, dict(kind=kind, complete=not missing, missing_images=missing,
                     image_names=[n.get('name') for n in root.findall('image')],
                     annotation_trees_preserved=True, metadata_removed=True, sources=audits)


def preflight_output(path: Path, data: bytes, sources=()):
    for src in sources:
        if path.resolve() == Path(src).resolve() or (path.exists() and path.samefile(src)):
            raise ValueError('Output aliases a source XML')
    if path.exists() and path.read_bytes() != data:
        raise FileExistsError('Existing output differs; preserved: ' + str(path))


def write_new_or_identical(path: Path, data: bytes, sources=()):
    preflight_output(path, data, sources)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(data)

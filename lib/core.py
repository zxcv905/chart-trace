"""Input isolation, evidence, contracts and safe source-preserving edits."""
import csv
import hashlib
import importlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path


def dump(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    temp.replace(path)


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inside(root, relative):
    root = Path(root).resolve()
    candidate = Path(relative)
    if candidate.is_absolute() or '..' in candidate.parts or ':' in str(relative) or '\\' in str(relative):
        raise ValueError('Only relative, input-contained paths allowed: ' + str(relative))
    path = (root / candidate).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Path escapes input root')
    if any(p.is_symlink() for p in [root / Path(*candidate.parts[:i]) for i in range(1, len(candidate.parts)+1)]):
        raise ValueError('Input symlink forbidden')
    return path


def check(name, ok, detail=''):
    return {'check': name, 'result': 'not_checked' if ok is None else 'pass' if ok else 'fail', 'detail': detail}


def probe():
    result = {'python': sys.version, 'platform': sys.platform, 'modules': {}, 'commands': {}}
    for name in ['PIL', 'fontTools', 'matplotlib', 'cairosvg', 'fitz', 'pdfplumber', 'pypdf', 'defusedxml', 'jsonschema', 'openpyxl']:
        try:
            mod = importlib.import_module(name)
            result['modules'][name] = {'available': True, 'version': str(getattr(mod, '__version__', 'unknown'))}
        except Exception as exc:
            result['modules'][name] = {'available': False, 'error': str(exc)}
    for name in ['dot', 'inkscape', 'rsvg-convert', 'pdftotext', 'pdftoppm', 'pdfinfo', 'pdffonts', 'pdfimages', 'fc-list']:
        exe = shutil.which(name)
        entry = {'path': exe}
        if exe:
            try:
                flag = '-V' if name in {'dot','fc-list'} else '-v' if name.startswith('pdf') else '--version'
                p = subprocess.run([exe, flag], capture_output=True, text=True, timeout=10, errors='replace')
                entry.update(returncode=p.returncode, version=(p.stdout + p.stderr)[:1000])
            except Exception as exc:
                entry['error'] = str(exc)
        result['commands'][name] = entry
    return result


def safe_svg(path):
    data = Path(path).read_bytes()
    if re.search(br'<!DOCTYPE|<!ENTITY|<\?xml-stylesheet', data, re.I):
        raise ValueError('External XML declarations/stylesheets forbidden')
    root = ET.fromstring(data)
    if root.tag.rsplit('}', 1)[-1] != 'svg':
        raise ValueError('Not an SVG root')
    ids = []
    for node in root.iter():
        tag = node.tag.rsplit('}', 1)[-1]
        if tag in {'script', 'foreignObject', 'image', 'animate', 'set'}:
            raise ValueError('Unsupported active or embedded SVG element: ' + tag)
        if node.get('id'):
            ids.append(node.get('id'))
        for key, value in node.attrib.items():
            key = key.rsplit('}', 1)[-1]
            if key.lower().startswith('on') or (key == 'href' and not value.startswith('#')):
                raise ValueError('External/active SVG attribute forbidden')
            for target in re.findall(r'url\s*\((.*?)\)', value, re.I):
                if not target.strip(' \"\'').startswith('#'):
                    raise ValueError('External SVG URL forbidden')
        if tag == 'style' and re.search(r'@import|url\s*\(', node.text or '', re.I):
            raise ValueError('SVG stylesheet resources forbidden')
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate SVG IDs')
    return root


def load_case(case_path):
    case_path = Path(case_path).resolve()
    case = read(case_path)
    if not isinstance(case, dict):
        raise ValueError('case.json must be an object')
    root = case_path.parent
    task = inside(root, case.get('task_file', 'task.md'))
    return case, root, task.read_text(encoding='utf-8-sig')


def contract_schema(contract):
    """Interpret supported contracts without treating schema metadata as output fields."""
    types = {'string', 'object', 'array', 'number', 'integer', 'boolean', 'null'}
    def spec(value):
        if isinstance(value, dict):
            return value
        if isinstance(value, str):
            prefix = value.split(':', 1)[0].strip().lower()
            return {'type': prefix} if prefix in types else {'type': 'string'} if prefix.startswith('path') else {}
        raise ValueError('Unsupported field descriptor')
    if isinstance(contract, dict) and 'properties' in contract:
        if not isinstance(contract['properties'], dict):
            raise ValueError('properties must be an object')
        return {**contract, 'type': 'object'}
    if isinstance(contract, dict) and 'fields' in contract and len(contract) == 1:
        return contract_schema(contract['fields'])
    if isinstance(contract, list):
        props, required = {}, []
        for item in contract:
            if isinstance(item, str):
                props[item] = {}
                required.append(item)
            elif isinstance(item, dict) and isinstance(item.get('name'), str):
                if not isinstance(item.get('required', True), bool):
                    raise ValueError('Field-list required must be boolean')
                props[item['name']] = {k: v for k, v in item.items() if k not in {'name', 'required'}}
                if item.get('required', True):
                    required.append(item['name'])
            else:
                raise ValueError('Unsupported contract field list')
        return {'type': 'object', 'properties': props, 'required': required}
    if isinstance(contract, dict):
        props, required = {}, []
        for key, descriptor in contract.items():
            field = dict(spec(descriptor))
            optional = isinstance(field.get('required'), bool) and not field['required']
            if isinstance(field.get('required'), bool):
                field.pop('required')
            props[key] = field
            if not optional:
                required.append(key)
        return {'type': 'object', 'properties': props, 'required': required}
    raise ValueError('Missing/unsupported output_contract')


def contract_errors(schema, result):
    def schemas(value, path='$'):
        yield value, path
        if not isinstance(value, dict):
            return
        for key in {'properties','patternProperties','$defs','definitions','dependentSchemas'}:
            if isinstance(value.get(key), dict):
                for name, child in value[key].items():
                    yield from schemas(child, path + '.' + key + '.' + name)
        for key in {'additionalProperties','unevaluatedProperties','additionalItems','unevaluatedItems',
                    'items','contains','propertyNames','if','then','else','not','contentSchema'}:
            if isinstance(value.get(key), (dict,bool)):
                yield from schemas(value[key], path + '.' + key)
            elif key=='items' and isinstance(value.get(key),list):
                for i, child in enumerate(value[key]):
                    yield from schemas(child, path + '.items[' + str(i) + ']')
        for key in {'allOf','anyOf','oneOf','prefixItems'}:
            if isinstance(value.get(key), list):
                for i, child in enumerate(value[key]):
                    yield from schemas(child, path + '.' + key + '[' + str(i) + ']')
        if isinstance(value.get('dependencies'),dict):
            for key, child in value['dependencies'].items():
                if isinstance(child,(dict,bool)):
                    yield from schemas(child,path + '.dependencies.' + key)
    forbidden = [path + ': external or invalid schema references are not resolved'
                 for s,path in schemas(schema) if isinstance(s,dict)
                 for key,value in s.items() if key in {'$ref','$dynamicRef','$recursiveRef'}
                 and (not isinstance(value,str) or not value.startswith('#'))]
    if forbidden:
        return forbidden
    try:
        import jsonschema
        validator_class = jsonschema.validators.validator_for(
            schema, default=jsonschema.Draft202012Validator if '$schema' not in schema else None)
        if validator_class is None:
            return ['Unknown JSON Schema dialect: ' + str(schema.get('$schema'))]
        validator_class.check_schema(schema)
        formats = jsonschema.FormatChecker()
        errors = [path + ': unsupported format check ' + s['format'] for s,path in schemas(schema)
                  if isinstance(s,dict) and isinstance(s.get('format'),str) and s['format'] not in formats.checkers]
        errors.extend(str(e.json_path) + ': ' + e.message
                      for e in validator_class(schema, format_checker=formats).iter_errors(result))
        return errors
    except ImportError:
        errors = []
        annotations = {'description','title','$schema','$comment','$id','default','examples','deprecated','readOnly','writeOnly'}
        assertions = {'type','enum','const','required','properties','additionalProperties','items',
                      'minItems','maxItems','uniqueItems','minLength','maxLength','pattern',
                      'minimum','maximum','exclusiveMinimum','exclusiveMaximum'}
        types = {'object','array','string','number','integer','boolean','null'}
        def inspect(s, p='$'):
            if isinstance(s, bool):
                return
            if not isinstance(s, dict):
                errors.append(p + ': schema must be an object or boolean')
                return
            for key in set(s) - annotations - assertions:
                errors.append(p + ': full schema validator unavailable for keyword ' + key)
            if '$schema' in s and s['$schema'] not in {
                    'https://json-schema.org/draft/2020-12/schema',
                    'https://json-schema.org/draft/2019-09/schema',
                    'http://json-schema.org/draft-07/schema#',
                    'http://json-schema.org/draft-06/schema#'}:
                errors.append(p + ': unverified JSON Schema dialect')
            typ = s.get('type')
            if typ is not None and not (isinstance(typ, str) and typ in types or
                    isinstance(typ, list) and typ and all(isinstance(t, str) and t in types for t in typ) and len(typ)==len(set(typ))):
                errors.append(p + ': invalid type declaration')
            if 'properties' in s and not isinstance(s['properties'], dict):
                errors.append(p + ': properties must be an object')
            else:
                for key, child in s.get('properties', {}).items():
                    inspect(child, p + '.properties.' + key)
            for key in ('items','additionalProperties'):
                if key in s:
                    inspect(s[key], p + '.' + key)
            required = s.get('required', [])
            if not isinstance(required, list) or not all(isinstance(k,str) for k in required) or len(required)!=len(set(required)):
                errors.append(p + ': required must contain distinct property names')
            if 'enum' in s and (not isinstance(s['enum'], list) or not s['enum']):
                errors.append(p + ': enum must be a nonempty array')
            for key in ('minItems','maxItems','minLength','maxLength'):
                if key in s and (type(s[key]) is not int or s[key] < 0):
                    errors.append(p + ': ' + key + ' must be a nonnegative integer')
            for key in ('uniqueItems',):
                if key in s and type(s[key]) is not bool:
                    errors.append(p + ': ' + key + ' must be boolean')
            for key in ('minimum','maximum','exclusiveMinimum','exclusiveMaximum'):
                if key in s and (type(s[key]) not in (int,float) or not math.isfinite(s[key])):
                    errors.append(p + ': ' + key + ' must be finite numeric')
            if 'pattern' in s:
                try:
                    re.compile(s['pattern'])
                except (TypeError,re.error):
                    errors.append(p + ': invalid regular expression pattern')
        inspect(schema)
        if errors:
            return errors
        def equal(a,b):
            if isinstance(a,bool) or isinstance(b,bool):
                return type(a) is type(b) and a==b
            if isinstance(a,dict) and isinstance(b,dict):
                return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
            if isinstance(a,list) and isinstance(b,list):
                return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
            return a==b
        def walk(s, v, p='$'):
            if isinstance(s, bool):
                if not s:
                    errors.append(p + ': prohibited by false schema')
                return
            typ = s.get('type')
            predicate = {'object': isinstance(v, dict), 'array': isinstance(v, list), 'string': isinstance(v, str),
                         'number': type(v) in (float,int) and math.isfinite(v),
                         'integer': type(v) in (float,int) and math.isfinite(v) and v==int(v),
                         'boolean': type(v) is bool, 'null': v is None}
            if typ is not None and not any(predicate[t] for t in ([typ] if isinstance(typ,str) else typ)):
                errors.append(p + ': wrong type ' + str(typ))
            if 'enum' in s and not any(equal(v,x) for x in s['enum']):
                errors.append(p + ': outside enum')
            if 'const' in s and not equal(v,s['const']):
                errors.append(p + ': differs from const')
            if isinstance(v, dict):
                errors.extend(p + ': missing ' + k for k in s.get('required', []) if k not in v)
                for k, child in s.get('properties', {}).items():
                    if k in v:
                        walk(child, v[k], p + '.' + k)
                for k in v:
                    if k not in s.get('properties', {}) and 'additionalProperties' in s:
                        walk(s['additionalProperties'],v[k],p + '.' + k)
            if isinstance(v, list):
                if 'items' in s:
                    for i, child in enumerate(v):
                        walk(s['items'], child, p + '[' + str(i) + ']')
                if 'minItems' in s and len(v)<s['minItems'] or 'maxItems' in s and len(v)>s['maxItems']:
                    errors.append(p + ': array length outside bounds')
                if s.get('uniqueItems') and any(equal(v[i],v[j]) for i in range(len(v)) for j in range(i)):
                    errors.append(p + ': array contains duplicate items')
            if isinstance(v,str):
                if 'minLength' in s and len(v)<s['minLength'] or 'maxLength' in s and len(v)>s['maxLength']:
                    errors.append(p + ': string length outside bounds')
                if 'pattern' in s and re.search(s['pattern'],v) is None:
                    errors.append(p + ': string does not match pattern')
            if type(v) in (int,float):
                for key, predicate in [('minimum',lambda a,b:a>=b),('maximum',lambda a,b:a<=b),
                                       ('exclusiveMinimum',lambda a,b:a>b),('exclusiveMaximum',lambda a,b:a<b)]:
                    if key in s and (not math.isfinite(v) or not predicate(v,s[key])):
                        errors.append(p + ': violates ' + key)
        walk(schema, result)
        return errors
    except Exception as exc:
        return ['Invalid or unsupported contract schema: ' + str(exc)]


def index_inputs(case, root, work):
    """Extract real text and locators; scanned pages remain explicitly unextracted."""
    paths = []
    def visit(value, key=''):
        if isinstance(value, dict):
            for k, v in value.items():
                if k != 'output_contract':
                    visit(v, k)
        elif isinstance(value, list):
            for v in value:
                visit(v, key)
        elif isinstance(value, str) and (key in {'path', 'file', 'source_file', 'task_file', 'file_path', 'relative_path'}
                                         or key in {'materials', 'attachments', 'files'} and Path(value).suffix.lower() in
                                         {'.csv','.tsv','.json','.xlsx','.svg','.pdf','.txt','.md','.png','.jpg','.jpeg'}):
            paths.append(value)
    visit(case)
    if 'task.md' not in paths and (root / 'task.md').is_file():
        paths.append('task.md')
    entries = []
    for rel in dict.fromkeys(paths):
        entry = {'path': rel, 'status': 'unread'}
        try:
            path = inside(root, rel)
            entry.update(sha256=sha(path), size_bytes=path.stat().st_size)
            if path.suffix.lower() in {'.txt', '.md', '.csv', '.tsv', '.json'}:
                entry['lines'] = [{'line': i, 'text': s} for i, s in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1)]
                entry['status'] = 'text_extracted'
            elif path.suffix.lower() == '.xlsx':
                try:
                    import openpyxl
                    book = openpyxl.load_workbook(path, read_only=True, data_only=False)
                    try:
                        entry['sheets'] = [{'name': ws.title, 'max_row': ws.max_row, 'max_column': ws.max_column,
                                            'rows': [[cell.value.isoformat() if hasattr(cell.value,'isoformat') else str(cell.value) if cell.value is not None and not isinstance(cell.value,(float,int,str,bool)) else cell.value for cell in row] for row in ws.iter_rows()]}
                                           for ws in book.worksheets]
                        entry['status'] = 'workbook_indexed_requires_native_header_review'
                    finally:
                        book.close()
                except ImportError:
                    entry['status'] = 'needs_native_xlsx_reader_openpyxl_unavailable'
            elif path.suffix.lower() == '.svg':
                xml = safe_svg(path)
                entry['elements'] = [{'id': e.get('id'), 'tag': e.tag.rsplit('}', 1)[-1], 'attributes': e.attrib,
                                      'text': ''.join(e.itertext()) if e.tag.rsplit('}',1)[-1] in {'text','tspan'} else ''}
                                     for e in xml.iter() if e.get('id')]
                entry['status'] = 'svg_indexed'
            elif path.suffix.lower() == '.pdf':
                exe = shutil.which('pdftotext')
                if exe:
                    p = subprocess.run([exe, '-layout', str(path), '-'], capture_output=True, timeout=45)
                    if p.returncode:
                        raise ValueError(p.stderr.decode(errors='replace'))
                    entry['pages'] = [{'page': i, 'text': s} for i, s in enumerate(p.stdout.decode('utf-8', errors='replace').split('\f'), 1) if s.strip()]
                    entry['status'] = 'text_extracted_requires_page_review' if entry['pages'] else 'needs_ocr_and_visual_review'
                else:
                    entry['status'] = 'needs_agent_pdf_tool'
            else:
                entry['status'] = 'needs_native_or_visual_reader'
        except Exception as exc:
            entry.update(status='failed', error=str(exc))
        entries.append(entry)
    dump(Path(work) / 'materials.json', entries)
    digest=[]
    for i,e in enumerate(entries,1):
        item={k:e.get(k) for k in ('path','status','sha256','size_bytes')}
        item['id']='S'+str(i)
        if 'lines' in e:item.update(line_count=len(e['lines']),preview=[v['text'][:300] for v in e['lines'][:4]])
        if 'sheets' in e:item['sheets']=[dict(name=s['name'],rows=s['max_row'],columns=s['max_column'],preview=[r[:15] for r in s['rows'][:4]]) for s in e['sheets']]
        if 'elements' in e:item['id_preview']=[n['id'] for n in e['elements'] if n['id']][:25]
        digest.append(item)
    dump(Path(work)/'source_index.json',dict(materials=digest,sources=[{k:e[k] for k in ('id','path','sha256')} for e in digest if e['sha256']]))
    return entries


def norm(value):
    return ' '.join(unicodedata.normalize('NFC', str(value)).split())


def audit_ir(ir, root):
    checks, errors = [], []
    schema = read(Path(__file__).resolve().parent.parent/'schema/figure_ir.schema.json')
    structural = contract_errors(schema,ir)
    checks.append(check('IR schema',not structural,structural))
    if structural:
        return checks
    if ir['mode'] in {'schematic','mechanism','custom_svg'}:
        checks.append(check('nonempty scientific entities',bool(ir.get('entities'))))
    sources = {s['id']: s for s in ir.get('sources', [])}
    checks.append(check('source ID uniqueness', len(sources)==len(ir.get('sources', [])),
                        'Duplicate source IDs are forbidden'))
    for source in sources.values():
        path = inside(root, source['path'])
        ok = source.get('sha256') == sha(path)
        checks.append(check('source hash: ' + source['id'], ok, source['path']))
    evidence = {e['id']: e for e in ir.get('evidence', [])}
    for e in evidence.values():
        source = sources.get(e.get('source_id'))
        if not source:
            checks.append(check('evidence: ' + e['id'], False, 'Unknown source'))
            continue
        path = inside(root, source['path'])
        loc = e.get('locator', {})
        ok, detail = False, 'Unsupported locator; needs native source review'
        if 'line_start' in loc:
            lines = path.read_text(encoding='utf-8-sig').splitlines()
            start, end = loc['line_start'], loc.get('line_end', loc['line_start'])
            ok = isinstance(start, int) and isinstance(end, int) and 1 <= start <= end <= len(lines)
            fragment = '\n'.join(lines[start-1:end]) if ok else ''
            ok = ok and bool(norm(e.get('quote', ''))) and norm(e['quote']) in norm(fragment)
            detail = {'locator': loc, 'quote_matched': ok, 'semantic_entailment': 'separate Agent review'}
        elif 'element_id' in loc:
            xml = safe_svg(path)
            nodes = [n for n in xml.iter() if n.get('id') == loc['element_id']]
            ok = len(nodes) == 1 and (not e.get('quote') or norm(e['quote']) in norm(''.join(nodes[0].itertext())))
            detail = loc
        elif 'row' in loc and 'column' in loc:
            from .table import load_table
            table = load_table(source, root, loc.get('sheet'), loc.get('header_row', 1))
            matches = [r for r in table['rows'] if r['row'] == loc['row']]
            expected = str(e.get('raw_value', e.get('quote', '')))
            ok = len(matches) == 1 and loc['column'] in table['columns'] and matches[0]['values'][loc['column']] == expected
            detail = {'locator':loc, 'actual_value':matches[0]['values'].get(loc['column']) if matches else None,
                      'source_cell':matches[0]['cells'].get(loc['column']) if matches else None}
        elif 'page' in loc:
            try:
                p = subprocess.run([shutil.which('pdftotext') or 'pdftotext','-f',str(loc['page']),'-l',str(loc['page']),str(path),'-'], capture_output=True, timeout=30)
                ok = p.returncode == 0 and bool(norm(e.get('quote',''))) and norm(e['quote']) in norm(p.stdout.decode('utf-8',errors='replace'))
                detail = 'Text matched on physical page; inspect actual figure/page separately'
            except Exception as exc:
                detail = str(exc)
        checks.append(check('evidence: ' + e['id'], ok, detail))
    objects = ir.get('entities', []) + ir.get('relations', []) + ir.get('groups', [])
    ids = [o['id'] for o in objects]
    checks.append(check('semantic ID uniqueness', len(ids) == len(set(ids)) and len(evidence) == len(ir.get('evidence', []))))
    for obj in objects + ir.get('edits', []):
        refs = obj.get('evidence_ids', [])
        checks.append(check('evidence links: ' + str(obj.get('id', obj.get('target_id'))), bool(refs) and all(e in evidence for e in refs)))
        for attribute in obj.get('attributes',[]):
            refs=attribute.get('evidence_ids',[])
            checks.append(check('attribute evidence: '+str(obj.get('id'))+'/'+str(attribute.get('name')),bool(refs) and all(e in evidence for e in refs)))
    if ir.get('mode') == 'chart':
        chart = ir.get('chart', {})
        checks.append(check('chart workorder evidence', bool(chart.get('evidence_ids')) and all(e in evidence for e in chart.get('evidence_ids',[]))))
        for panel in chart.get('panels', []):
            refs = panel.get('evidence_ids', [])
            checks.append(check('panel evidence links: '+str(panel.get('id')), bool(refs) and all(e in evidence for e in refs)))
        for index, edit in enumerate(chart.get('data_edits', [])):
            refs = edit.get('evidence_ids', [])
            checks.append(check('data edit evidence links: '+str(index), bool(refs) and all(e in evidence for e in refs)))
    entity_ids = {e['id'] for e in ir.get('entities', [])}
    group_ids = {e['id'] for e in ir.get('groups', [])}
    for edge in ir.get('relations', []):
        checks.append(check('edge endpoints: ' + edge['id'], edge.get('source') in entity_ids and edge.get('target') in entity_ids))
        if edge.get('kind') in {'association', 'bind', 'correlation'}:
            checks.append(check('noncausal direction: ' + edge['id'], edge.get('directed') is False))
    parents = {o['id']: o.get('group_id') for o in ir.get('groups', []) + ir.get('entities', [])}
    for key in parents:
        seen, current = {key}, parents[key]
        while current:
            if current in seen or current not in group_ids:
                errors.append('Invalid or cyclic containment: ' + key)
                break
            seen.add(current)
            current = parents.get(current)
    checks.append(check('acyclic containment', not errors, errors))
    canvas = ir.get('canvas', {})
    checks.append(check('positive physical canvas', all(isinstance(canvas.get(k), (int,float)) and canvas[k] > 0 for k in ['width_mm','height_mm','dpi'])))
    return checks


def canonical(node, allowed=None):
    allowed = allowed or {}
    attrs = dict(node.attrib)
    text = node.text or ''
    if not text.strip() and node.tag.rsplit('}', 1)[-1] not in {'text', 'tspan'}:
        text = ''
    for field in allowed.get(node.get('id'), []):
        if field == 'text':
            text = '[allowed]'
        else:
            # Mask an allowed attribute on both sides, including absent -> added.
            attrs[field] = '[allowed]'
    tail = node.tail if (node.tail or '').strip() else ''
    return (node.tag, tuple(sorted(attrs.items())), text, tail, tuple(canonical(c, allowed) for c in node))


def edit_svg(ir, root, out):
    source = next(s for s in ir['sources'] if s['id'] == ir['edit_source_id'])
    original = inside(root, source['path'])
    before = safe_svg(original)
    after = safe_svg(original)
    nodes = {n.get('id'): n for n in after.iter() if n.get('id')}
    allowed, changes = {}, []
    defs_ids = {e.get('id') for n in after.iter() if n.tag.rsplit('}',1)[-1] in {'defs','marker','pattern','symbol'} for e in n.iter()}
    for patch in ir.get('edits', []):
        target = patch['target_id']
        if target not in nodes or target in defs_ids:
            raise ValueError('Missing target or shared definition edit requires explicit cloning: ' + target)
        n = nodes[target]
        operation = patch.get('operation', patch.get('op'))
        if operation in {'set_text', 'replace_text'}:
            if len(n) or n.tag.rsplit('}',1)[-1] not in {'text','tspan'}:
                raise ValueError('Text edits require a leaf text/tspan')
            field, old, new = 'text', n.text, patch['new_value']
        elif operation == 'set_attribute':
            field = patch['attribute']
            if len(n) or n.tag.rsplit('}',1)[-1] not in {'text','tspan','rect','circle','ellipse','line','path','polyline','polygon'}:
                raise ValueError('Attribute edits on containers/shared uses require explicit dependent-change handling')
            if field not in {'x','y','cx','cy','width','height','fill','stroke','stroke-width','font-size','font-family'}:
                raise ValueError('Unsupported patch field: ' + field)
            old, new = n.get(field), str(patch['new_value'])
        else:
            raise ValueError('Unsupported patch operation')
        if old != patch['old_value']:
            raise ValueError('Patch precondition mismatch: ' + target)
        if field == 'text':
            n.text = new
        else:
            n.set(field, new)
        allowed.setdefault(target, []).append(field)
        changes.append({'target_id':target,'field':field,'before':old,'after':new,'evidence_ids':patch['evidence_ids'],
                        'human_confirmation':'not_obtained'})
    preserved = canonical(before, allowed) == canonical(after, allowed)
    if not preserved:
        raise ValueError('Non-target SVG changed')
    out = Path(out)
    shutil.copyfile(original, out / 'original.svg')
    candidate = out / 'figure.svg.candidate'
    try:
        ET.ElementTree(after).write(candidate, encoding='utf-8', xml_declaration=True)
        safe_svg(candidate)
        candidate.replace(out / 'figure.svg')
    finally:
        candidate.unlink(missing_ok=True)
    unchanged = [n.get('id') for n in before.iter() if n.get('id') and n.get('id') not in allowed]
    audit = {'original_sha256':sha(original),'output_sha256':sha(out/'figure.svg'),'changes':changes,
             'non_target_preserved':preserved,'non_target_ids':unchanged,'non_target_count':len(unchanged),
             'comparison':'ordered XML structure + sorted attributes + meaningful text; allowed fields masked',
             'human_confirmation':'not_obtained'}
    dump(out / 'edit_audit.json', audit)
    return {'checks':[check('non-target XML preservation',preserved,{'unchanged_ids':unchanged})], 'changes':changes}

"""Cross-format and source provenance verification for the actual output files."""
import csv,hashlib,json,math,re,subprocess,shutil
from pathlib import Path
from xml.etree import ElementTree as ET

def digest(p):
    h=hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,obj):p.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def check(name,ok,detail=''):return dict(check=name,result='pass' if ok else 'fail',detail=detail)
def need(condition,why):
    if not condition:raise ValueError(why)
def cited(path,loc,q):
    tidy=lambda v:''.join(str(v).replace('\u00ad','').split())
    if not tidy(q):return False
    if 'page' in loc and path.suffix.lower()=='.pdf':
        i=loc['page'];need(type(i) is int and i>=1,'positive physical page required')
        for flags in (['-layout'],[]):
            txt=subprocess.run(['pdftotext','-enc','UTF-8',*flags,'-f',str(i),'-l',str(i),str(path),'-'],timeout=25,capture_output=True,check=True).stdout.decode('utf8','replace')
            if tidy(q) in tidy(txt):return True
        return False
    if 'row' in loc and path.suffix.lower() in ('.csv','.tsv'):
        with path.open(encoding='utf-8-sig',newline='') as f:
            rows=csv.reader(f,delimiter='\t' if path.suffix.lower()=='.tsv' else ',')
            header=next(rows)
            need(header.count(loc['column'])==1,'ambiguous column')
            return any(i==loc['row'] and tidy(q)==tidy(row[header.index(loc['column'])]) for i,row in enumerate(rows,2))
    lines=path.read_text(encoding='utf-8-sig').splitlines()
    a=loc['line_start'];b=loc.get('line_end',a)
    return 1<=a<=b<=len(lines) and tidy(q) in tidy(' '.join(lines[a-1:b]))

def precheck(task,ir,out):
    try:
        c=ir['canvas'];w,h,dpi=(float(c[k]) for k in ('width_mm','height_mm','dpi'))
        need(all(math.isfinite(k) and k>0 for k in (w,h,dpi)) and w*h*(dpi/25.4)**2<=90000000,'invalid or oversized canvas')
        if ir.get('mode')=='edit':
            need(ir.get('edits'),'missing edits')
            for e in ir['edits']:
                need(e.get('old_value')!=e.get('new_value') or e.get('operation') in ('move_component','move','set_geometry') or 'old_value' not in e,'no change for '+e['target_id'])
        from subject import inspect_plan
        return inspect_plan(ir,out)
    except (KeyError,TypeError,ValueError,IndexError) as exc:
        return [check('plan consistency',False,str(exc))]

def ids_for(ir):
    data={}
    for key in ('entities','instances','compartments','groups','relations','data_encodings','components','flows','steps','step_relations','panels','edits'):
        for e in ir.get(key,[]):
            k=e.get('id') if key!='edits' else e['target_id']
            data.setdefault(k,[]).extend(e.get('evidence_ids',[]))
    if ir.get('mode')=='chart':
        data['chart']=ir['chart'].get('evidence_ids',[])
        for i,p in enumerate(ir['chart'].get('panels',[]),1):data[p.get('id','panel-'+str(i))]=p.get('evidence_ids',[])
    return data

def raster_preview(out):
    from PIL import Image,ImageChops,ImageStat
    png=out/'figure.png'
    with Image.open(png) as im:
        im.load();im.thumbnail((480,480))
        thumb=im.convert('RGB');thumb.save(out/'thumbnail.png')
    if not shutil.which('pdftoppm'):return {'status':'unavailable','manual':'Open the PDF with a local reader'}
    r=subprocess.run(['pdftoppm','-png','-scale-to','900','-singlefile',str(out/'figure.pdf'),str(out/'pdf-view')],timeout=35,capture_output=True)
    need(r.returncode==0,'PDF could not be rasterized')
    with Image.open(out/'pdf-view.png') as p:
        p.load();ratio=p.width/p.height
        need(abs(ratio/(thumb.width/thumb.height)-1)<.025,'PDF vs PNG aspect discrepancy')
        p=p.convert('RGB').resize(thumb.size,Image.Resampling.LANCZOS)
        need(any(a!=b for a,b in p.getextrema()),'blank PDF')
        delta=ImageChops.difference(thumb,p)
        return dict(status='rendered',pdf_view='pdf-view.png',mean_channel_difference=ImageStat.Stat(delta).mean,interpretation='Antialiasing and text metrics vary. Inspect both previews.')

def file_state(out,root):
    excludes={'diagnostics.json','result.json','run_history.json','review.json','review_template.json','proof.json'}
    return dict(inputs={p.relative_to(root).as_posix():digest(p) for p in sorted(root.rglob('*')) if p.is_file() and not p.is_symlink()},
        outputs={p.relative_to(out).as_posix():digest(p) for p in sorted(out.rglob('*')) if p.is_file() and not p.is_symlink() and p.relative_to(out).as_posix() not in excludes})

def release_checks(task,args,ir,root,out,result):
    if args.command not in ('build','verify'):return []
    items=ids_for(ir)
    path=out/'proof.json'
    checks=[]
    try:
        if args.command=='build':
            need(all((out/f).is_file() and (out/f).stat().st_size for f in ('figure.svg','figure.pdf','figure.png')),'incomplete graphics exports')
            # Prior runner checks SVG safety. Do not resolve external resources.
            raw=(out/'figure.svg').read_bytes()
            need(b'<!DOCTYPE' not in raw and b'<!ENTITY' not in raw,'unsafe SVG')
            svg=ET.fromstring(raw);nodes={e.get('id'):e for e in svg.iter() if e.get('id')}
            need(len(nodes)==sum(bool(e.get('id')) for e in svg.iter()),'duplicate SVG ID')
            source={s['id']:s for s in ir['sources']}
            ev={e['id']:dict(e,path=source[e['source_id']]['path']) for e in ir['evidence']}
            by_evidence={k:[] for k in ev}
            for k,refs in items.items():
                for ref in set(refs):by_evidence[ref].append(k)
            for node in nodes.values():
                for ref in node.get('data-evidence','').split(','):
                    if ref in ev and node.get('id') not in by_evidence[ref]:by_evidence[ref].append(node.get('id'))
            compare=raster_preview(out)
            save(out/'trace.json',dict(case_id=ir.get('case_id'),source=source,evidence=ev,semantic_items=items,linked_objects=by_evidence,
                rendered_layer_ids=[k for k in nodes if k.startswith('layer-')],unused_evidence=[k for k,v in by_evidence.items() if not v],preview_check=compare))
            from subject import inspect_svg
            extra=inspect_svg(ir,nodes,out)
            for c in extra:c['stage']='build'
            checks.extend(extra)
            if ir.get('mode')=='edit':
                from PIL import Image,ImageChops
                with Image.open(out/'before.png') as before, Image.open(out/'figure.png') as after:
                    a,b=before.convert('RGB'),after.convert('RGB')
                    if a.size==b.size:
                        diff=ImageChops.difference(a,b);area=diff.getbbox()
                        if area:diff.save(out/'edit-delta.png')
                        save(out/'edit-pixels.json',dict(bounds=area,visual_change=bool(area),targets=list(items)))
            from publication_extra import report
            report(ir,out,svg,nodes,ev,items)
            from series_map import audit as inspect_series
            inspect_series(ir,out,nodes)
            lock=file_state(out,root)
            save(path,lock)
            hashes={k:digest(out/v) for k,v in [('figure_sha256','figure.svg'),('ir_sha256','figure_ir.json'),('preview_sha256','figure.png'),('proof_sha256','proof.json')]}
            tmpl=dict(**hashes,reviewer='',review_method='',semantic_review=dict(status='pending',items=[dict(element_id=k,status='pending',reason='') for k in items]),visual_review=dict(status='pending',observations=[]),pdf_review=dict(status='pending',observations=[]),coverage=dict(status='pending',detail=''),uncertainty=[])
            if ir.get('mode')=='edit':tmpl['before_review']=dict(status='pending',observations=[])
            save(out/'review_template.json',tmpl)
            checks.append(check('review after rendering required',False,'Inspect PNG and PDF. Fill review_template.json in work, then verify.'))
        else:
            need(path.is_file() and read(path)==file_state(out,root),'input, output or evidence files changed since build')
            need(args.review and Path(args.review).is_file(),'native review missing')
            r=read(Path(args.review))
            need(r.get('proof_sha256')==digest(path),'review refers to a different proof')
            need(r.get('reviewer','').strip() and r.get('review_method','').strip() and r.get('coverage',{}).get('detail','').strip(),'reviewer, method and coverage detail required')
            for k in ['visual_review','pdf_review']+(['before_review'] if ir.get('mode')=='edit' else []):
                v=r.get(k,{})
                need(v.get('status')=='pass' and any(str(x).strip() for x in v.get('observations',[])),k+' missing')
            rows=r['semantic_review']['items']
            need(len(rows)==len(items) and {x['element_id'] for x in rows}==set(items) and all(x['status']=='supported' and x.get('reason','').strip() for x in rows),'review coverage or evidence reasons incomplete')
            checks.append(check('source, PDF, SVG, PNG and evidence bound to current review',True))
        result['artifact'].update(figure_key='figure-key.md',print_check='print-check.json',print_proof='print-proof.png',trace='trace.json',proof='proof.json',thumbnail='thumbnail.png')
    except Exception as e:
        c=check('release verification',False,str(e))
        if args.command=='build':c['stage']='build'
        checks.append(c)
    return checks

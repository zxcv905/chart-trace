"""Editable panel labels, publication-size text audit and reader-facing evidence keys."""
import csv, json, math, re
from xml.etree import ElementTree as ET
from grounding import need,write
def branches(ir):
    data={}
    for k,start,end in [('relations','source','target'),('flows','source_component','target_component'),('step_relations','source_step','target_step')]:
        for e in ir.get(k,[]):
            x,y=e[start],e[end]
            if e.get('direction')=='target_to_source':x,y=y,x
            one_way=e.get('directed',True) and e.get('direction')!='undirected' and e.get('kind') not in ['association','binding','bind','correlation','unknown','conditional']
            if k=='relations' and 'direction' in e:one_way=e['direction']!='undirected'
            data[e['id']]=dict(start=x,end=y,directed=one_way,kind=e['kind'],condition=e.get('condition') or e.get('qualifier'),support=e.get('evidence_status'),refs=e.get('evidence_ids',[]),ports=[e.get('source_port'),e.get('target_port')])
    return data
def routes(ir,paths):
    data=branches(ir)
    for p in paths:
        seq=p['nodes'];edges=p['edges']
        need(edges and len(seq)==len(edges)+1,'reading path requires one more node than edge')
        for x,key,y in zip(seq,edges,seq[1:]):
            e=data[key]
            a,b=e['start'],e['end']
            need((x,y)==(a,b) or (not e['directed'] and (x,y)==(b,a)),'direction or endpoint differs from author path '+key)
            if p.get('directed'):need(e['directed'],'undirected step on a directed reading path '+key)
    return data
def decorate(ir,settings,out):
    if not settings:return
    tags=settings.get('tags',[])
    if tags:
        need(ir['mode'] not in ['edit','custom_svg'],'panel tags require generated graphics')
        p=out/'figure.svg';raw=p.read_bytes()
        need(b'<!DOCTYPE' not in raw and b'<!ENTITY' not in raw,'unsafe svg')
        doc=ET.fromstring(raw);ids={x.get('id') for x in doc.iter()}
        def q(n):return '{http://www.w3.org/2000/svg}'+n
        vx,vy,w,h=map(float,doc.get('viewBox').replace(',',' ').split())
        ancestors=[x for x in doc.iter() if x.get('font-family')]
        family=ancestors[0].get('font-family') if ancestors else 'DejaVu Sans'
        pts=float(settings.get('tag_pt',10))
        need(6<=pts<=22,'tag_pt outside 6–22 pt')
        fs=pts*w*25.4/72/ir['canvas']['width_mm']
        layer=ET.SubElement(doc,q('g'),id='layer-panel-letters')
        letters=set()
        for j,row in enumerate(tags):
            x=vx+w*row['x'];y=vy+h*row['y']
            token=row['text'];k='panel-letter-'+str(j+1)
            need(row['target'] in ids and k not in ids and re.fullmatch('[A-Za-z][0-9]?',token) and token not in letters,'panel tag requires a unique letter and an existing SVG target')
            need(vx<=x<=vx+w-len(token)*fs and vy+fs<=y<=vy+h-.3*fs,'panel tag outside viewBox')
            letters.add(token)
            t=ET.SubElement(layer,q('text'),{'x':str(x),'y':str(y),'font-family':family,'font-size':str(fs),'font-weight':'bold','fill':'#162e42','id':k,'data-target':row['target']});t.text=token
        ET.register_namespace('', 'http://www.w3.org/2000/svg')
        ET.ElementTree(doc).write(p,encoding='utf8',xml_declaration=True)
    write(out/'publication_options.json',settings)
def measurements(svg,canvas):
    _,_,W,H=map(float,svg.get('viewBox','0 0 0 0').replace(',',' ').split())
    if min(W,H)<=0:return {'mode':'not measured'}
    scale=min(canvas['width_mm']/W,canvas['height_mm']/H)*72/25.4
    items=[]
    def visit(n,pt=None,transformed=False):
        changed=transformed or bool(n.get('transform'))
        if n.get('font-size') is not None:
            val=n.get('font-size','')
            pt=round(float(val)*scale,2) if re.fullmatch(r'[\d]+(?:\.\d+)?',val) else None
        if n.tag.rsplit('}',1)[-1]=='text':
            items.append(dict(id=n.get('id'),pt=pt if not changed else None,text=''.join(n.itertext())[:180]))
        for c in n:visit(c,pt,changed)
    visit(svg)
    return dict(text=items,estimated_minimum_pt=min((t['pt'] for t in items if t['pt']),default=None),unmeasured=[t['id'] for t in items if t['pt'] is None],width_mm=canvas['width_mm'])
def label(t):return ' '.join(str(t).split()).replace('|','／').replace('<','‹').replace('>','›')
def report(ir,out,svg,nodes,ev,items):
    from PIL import Image, ImageOps
    with Image.open(out/'figure.png') as im:
        im.thumbnail((960,760))
        ImageOps.grayscale(im.convert('RGB')).save(out/'print-proof.png')
    options=out/'publication_options.json'
    cfg=json.loads(options.read_text('utf8')) if options.is_file() else {}
    stats=measurements(svg,ir['canvas'])
    paths=cfg.get('reading_paths',[])
    data=routes(ir,paths)
    notes=['# '+label(ir.get('title') or ir.get('mode')),'']
    if cfg.get('caption'):
        refs=cfg.get('evidence_ids',[])
        need(refs and set(refs)<=ev.keys(),'caption needs cited evidence IDs')
        notes.extend([label(cfg['caption'])+'  ['+', '.join(map(label,refs))+']',''])
    names={}
    for field in ('entities','instances','components','steps','groups','panels','compartments'):
        for item in ir.get(field,[]):
            names[item['id']]=item.get('label') or item.get('heading') or item['id']
    for e in ir.get('instances',[]):
        if not e.get('label'):names[e['id']]=names.get(e.get('entity_id'),e['id'])
    proof=[]
    if data:
        notes+=['## Connections / 连接与条件','']
        for k,v in data.items():
            a,b=v['start'],v['end'];pa,pb=v['ports']
            left=names.get(a,a)+(' ['+pa+']' if pa else '')
            right=names.get(b,b)+(' ['+pb+']' if pb else '')
            heading=left+(' → ' if v['directed'] else ' — ')+right
            note=' · '.join(filter(None,[k,heading,v['kind'],v['condition'],v['support'],', '.join(v['refs'])]))
            notes.append('- '+label(note))
            proof.append(dict(id=k,**v))
    if ir['mode']=='abstract':
        for p in ir['panels']:
            notes+=['','## '+label(p['heading']),label(p['claim'])+'  ['+', '.join(p['evidence_ids'])+']']
        if ir.get('takeaway'):notes+=['',label(ir['takeaway'])]
    if ir['mode']=='edit':
        notes+=['','## Changes / 修改范围']+['- '+label(e['target_id'])+' · '+label(e.get('operation','')) for e in ir['edits']]
    notes+=['','## Sources / 证据定位','']
    for key,e in ev.items():
        loc=', '.join(str(k)+'='+str(v) for k,v in e.get('locator',{}).items())
        notes.append('- '+label(key)+' · '+label(e.get('path',e['source_id']))+' · '+label(loc)+' · '+label(e.get('quote',''))[:220])
    (out/'figure-key.md').write_text('\n'.join(notes),encoding='utf8')
    for j,x in enumerate(cfg.get('tags',[])):
        node=nodes['panel-letter-'+str(j+1)]
        need(node.text==x['text'] and node.get('data-target')==x['target'],'incorrect subfigure label')
    threshold=float(cfg.get('inspect_below_pt',6))
    stats.update(inspect_small_text=[x['id'] for x in stats.get('text',[]) if x['pt'] is not None and x['pt']<threshold],connections=proof,paths=paths,tags=cfg.get('tags',[]),manual=['Inspect print proof for color-only distinctions and cropped text.','Inspect transformed text at intended physical size.'])
    write(out/'print-check.json',stats)
    if cfg.get('require_min_pt') is not None:
        cutoff=float(cfg['require_min_pt'])
        need(stats.get('estimated_minimum_pt') is not None and not stats.get('unmeasured') and stats['estimated_minimum_pt']>=cutoff,'declared text-size minimum not verified. Inspect print-check.json')

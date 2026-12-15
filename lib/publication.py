"""Physical chart styles, mark placement and independent checks on exported objects."""
import math,re
from functools import lru_cache
from xml.etree import ElementTree as ET
from PIL import ImageFont
from .core import check,dump
from .trace_chart import index,audit_ticks,audit_panel,audit_links

def need(ok,reason):
    if not ok:raise ValueError(reason)

def theme(chart):
    cfg=chart.get('style','paper')
    if isinstance(cfg,str):cfg={'preset':cfg}
    need(isinstance(cfg,dict) and set(cfg)<=set(['preset','font_pt','line_pt','palette','grid','dash']),'Unsupported chart style option')
    name=cfg.get('preset','paper')
    presets={
        'paper':(7.5,1.15,'#165A83 #C2502B #087865 #80509B #966313 #405265 #2886AC #A13D70'),
        'print':(8,1.2,'#1C252B #5E6972 #899298 #353F47 #455E71 #636457'),
        'talk':(9.5,1.65,'#134896 #B7431D #067267 #704E9D #995500 #456072')}
    need(name in presets,'Unknown style preset')
    size,line,palette=presets[name]
    palette=cfg.get('palette',palette.split())
    need(type(palette)==list and palette and all(re.fullmatch('#[0-9a-fA-F]{6}',c) for c in palette),'Use RGB palette strings')
    body=float(cfg.get('font_pt',size));lw=float(cfg.get('line_pt',line))
    need(5<=body<=18 and .3<=lw<=4,'Use 5–18 pt type and 0.3–4 pt data lines')
    return dict(preset=name,palette=palette,body_pt=body,line_pt=lw,grid=cfg.get('grid',True),dash=cfg.get('dash',True))

def common_domains(panels,chart,axis_fn):
    """An explicit source domain is never silently expanded."""
    for channel in ('x','y'):
        if not chart.get('share_'+channel):continue
        scales={(p.get(channel+'_scale'),p.get(channel+'_unit',''),bool(p.get(channel+'_reverse'))) for p in panels}
        need(len(scales)==1,'Shared axes require the same scales, units and directions')
        key=channel+'_domain'
        if next(iter(scales))[0]=='category':
            order=[list(dict.fromkeys(r["x"] for r in p['records'] if r['x'] is not None)) for p in panels]
            want=next((p['category_order'] for p in panels if p.get('category_order')),order[0])
            for p,values in zip(panels,order):
                need(set(want)==set(values) and p.get('category_order',want)==want,'Shared categories differ')
                p['category_order']=want
        else:
            explicit=[p[key] for p in panels if key in p]
            need(not explicit or all(d==explicit[0] for d in explicit),'Conflicting explicit shared domains')
            if explicit:domain=explicit[0]
            else:
                ds=[axis_fn(p,channel,p['records'],[0,1])['domain'] for p in panels]
                domain=[min(d[0] for d in ds),max(d[1] for d in ds)]
            for p in panels:p[key]=domain

def size_panels(panels,chart):
    for j,p in enumerate(panels):
        label=p.get('title','')
        if len(panels)>1:
            prefix=p.get('panel_label',chr(65+j))
            label=(prefix+'   '+(label or p['y_label'])).strip()
        p['_title']=label
        if not p.get('show_values',True) and p.get('n_column'):raise ValueError('Sample labels require show_values')
        if p.get('kind')=='boxplot' and not p.get('interval_label'):
            raise ValueError('Describe the supplied whiskers with interval_label, including any uncertainty')

def caption(prepared,zh):
    pieces=[]
    for p in prepared['panels']:
        if p.get('lower_column'):
            note=p.get('interval_label') or ('原表区间，类型未说明' if zh else 'Reported endpoints, type unspecified')
            if p['kind']=='boxplot':note=('须线表示' if zh else 'Whiskers show ')+note
            pieces.append(note)
    if any(r['status']=='missing' for r in prepared['records']):
        pieces.append('NA 表示缺失值' if zh else 'NA = missing value')
    return ('。' if zh else '. ').join(dict.fromkeys(pieces))

def draw_box(elem,marks,r,attrs,x,y,axis,project):
    half=min(24,r["bar_width_svg"]*.45)
    need(half>=4,"Box is too narrow. Increase width or split panels.")
    a,b=sorted(project(r[k],axis) for k in ("q1","q3"))
    col=r['color']
    pale='#'+''.join(f'{round(int(col[i:i+2],16)*.20+255*.80):02x}' for i in (1,3,5))
    bid=r['mark_id']+'-iqr'
    elem(marks,'rect',id=bid,x=x-half,y=a,width=2*half,height=b-a,fill=pale,
        stroke=col,stroke_width=1.3,data_key=r['data_key'],data_mark='iqr',data_series=r['series_id'])
    elem(marks,'line',attrs,x1=x-half,y1=y,x2=x+half,y2=y,stroke=col,stroke_width=2.6)
    r['geometry']={'kind':'boxplot','x':x,'median_y':y,'top':a,'bottom':b,'width':2*half,'iqr_id':bid}

def intersects(a,b,pad=0):
    return min(a[2],b[2])+pad>max(a[0],b[0]) and min(a[3],b[3])+pad>max(a[1],b[1])

def crosses(box,segment):
    """Clip one line segment to a text rectangle."""
    x,y,u,v=segment
    low,high=0.,1.
    for z,delta,l,h in ((x,u-x,box[0]-1.4,box[2]+1.4),(y,v-y,box[1]-1.4,box[3]+1.4)):
        if abs(delta)<1e-10:
            if z<l or z>h:return False
        else:
            t0,t1=sorted(((l-z)/delta,(h-z)/delta))
            low,high=max(low,t0),min(high,t1)
    return high>=low

@lru_cache(maxsize=24)
def face(path):return ImageFont.truetype(str(path),size=100)

@lru_cache(maxsize=4096)
def measure(path,txt,size):
    return face(path).getlength(txt)*size/100

def furniture(svg,style):
    body=style['body_pt']*25.4*4/72
    # Omit disabled grid lines entirely. Some PDF backends hairline-stroke
    # unpainted paths when the previous path had a visible stroke.
    for group in svg.iter():
        if group.get('id','').endswith('-grid'):
            group[:]=[n for n in group if '-grid-' not in n.get('id','') or (style['grid'] and '-y-grid-' in n.get('id',''))]
    for n in svg.iter():
        k=n.get('id','')
        if n.tag.endswith('}text'):
            if k.endswith('-value'):continue
            current=float(n.get('font-size','10'))
            n.set('font-size',str(round(max(current,body*(1.62 if k=='figure-title' else 1.18 if k.endswith('-title') else 1)),3)))
            if k=='figure-title':n.set('fill','#122f45')
            if k.endswith('-label') and '-tick-' not in k:n.set('fill','#233c50')
            if k.endswith('-missing'):n.set('font-weight','bold')
        elif '-grid-' in k:
            n.set('stroke','#dce4ea')

def finish_panel(panel_node,panel,layout,style,font_path,pi,segments):
    nodes={n.get('id'):n for n in panel_node.iter() if n.get('id')}
    marks=nodes['layer-'+panel['id']+'-marks']
    ann=nodes['layer-'+panel['id']+'-labels']
    x0,x1,y0,y1=[layout[k] for k in ['left','right','top','bottom']]
    dashes=['','6 3','2 2','8 3 2 3','8 2 2 2 2 2']
    enc={e['series_id']:e for e in panel['encoding']}
    for e in enc.values():
        others=[a for a in enc.values() if a['color'].lower()==e['color'].lower()]
        need(len(others)==1 or (panel['kind']=='line' and style['dash'] and len({a['series_index']%len(dashes) for a in others})==len(others)),'Ambiguous series color and shape')
    segs=[]
    marks[:]=sorted(marks,key=lambda n:n.get('data-mark') not in ('segment','error'))
    for n in panel_node.iter():
        e=enc.get(n.get('data-series'))
        if not e:continue
        if n.get('data-mark')=='segment' or (panel["kind"]=='line' and 'legend-swatch' in n.get("id","")):
            n.set('stroke-width',str(round(style['line_pt']*25.4*4/72,3)))
            dash=dashes[e['series_index']%len(dashes)] if style['dash'] else ''
            if dash:n.set('stroke-dasharray',dash)
        if n.get('data-mark')=='segment':
            vals=list(map(float,re.findall(r'[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?',n.get('d'),re.I)))
            segs.append(vals)
        if n.get('data-mark')=='observation' and n.tag.endswith('}circle'):
            dense=panel['kind']=='line' and len(panel['records'])>100*len(enc)
            n.set("r",str(.72 if dense else 3.45 if e["series_index"]%2==0 else 2.95))
            if dense:n.set('stroke','none')
    obstacles=[];todo=[];pad=2;missing=[]
    for r in panel['records']:
        if r['status']!='observed':
            k=r.get('missing_indicator_id')
            if k and k in nodes:
                label=nodes[k]
                label.set('fill',r['color'])
                xx,yy=float(label.get('x')),float(label.get('y'))
                start=yy
                while any(abs(xx-ax)<18 and abs(yy-ay)<13 for ax,ay in missing):yy-=15
                if yy<y0+10:raise ValueError('Too many NA labels at one position. Split the panel.')
                if yy!=start:label.set('y',str(yy))
                missing.append((xx,yy))
                obstacles.append((xx-8,yy-9,xx+8,yy+2))
            continue
        g=r['geometry'];kind=g['kind']
        if kind=='point':x,y=g['cx'],g['cy']
        elif kind=='bar':
            x=g['x']+g['width']/2;y=g['y'] if g['baseline']>g['y'] else g['y']+g['height']
            obstacles.append((g['x'],g['y'],g['x']+g['width'],g['y']+g['height']))
        elif kind=='zero_bar':x,y=(g['x1']+g['x2'])/2,g['y1']
        else:
            x,y=g['x'],g['median_y']
            obstacles.append((x-g['width']/2,g['top'],x+g['width']/2,g['bottom']))
        obstacles.append((x-4,y-4,x+4,y+4))
        lo,hi=y,y
        if r.get('error_geometry'):
            eg=r['error_geometry'];lo,hi=sorted((eg['lower_y'],eg['upper_y']))
            obstacles.append((x-4,lo-1,x+4,hi+1))
        k=f"p{pi}-r{r['rid']}-value"
        if k in nodes:todo.append((x,y,r,nodes[k],lo,hi))
    size=style['body_pt']*25.4*4/72
    occupied=[];placements=[];unresolved=[]
    # Try compact positions first. Competing series on the same x are
    # sorted top to bottom so their numeric labels remain attributable.
    place=sorted(todo,key=lambda item:(item[0],item[1]))
    for j,(x,y,r,n,lo,hi) in enumerate(place):
        text=n.text;w=measure(font_path,text,size)*1.03+2;h=size*1.13
        kind=r['geometry']['kind']
        right=x+w/2+7;left=x-w/2-7
        sides=[right,left] if x<(x0+x1)/2 else [left,right]
        top=lo-h/2-6;bottom=hi+h/2+6
        if kind=='boxplot':
            half=r["geometry"]["width"]/2
            choices=[(x+half+6+w/2,y),(x-half-6-w/2,y),(x,top),(x,bottom)]
        elif kind in ('bar','zero_bar'):
            choices=[(x,top),(x,bottom)] if y<=r['geometry'].get('baseline',y) else [(x,bottom),(x,top)]
        else:choices=[]
        below=j>0 and abs(place[j-1][0]-x)<6 and abs(place[j-1][1]-y)<h*2
        above=j+1<len(place) and abs(place[j+1][0]-x)<6 and abs(place[j+1][1]-y)<h*2
        if below:top,bottom=bottom,top
        choices.extend([(x,top),(x,bottom)])
        choices.extend((u,v) for v in (top,bottom,y,y-12,y+12,y-25,y+25,y-39,y+39) for u in sides)
        choices.extend((x,v) for v in (top-15,bottom+15,top-30,bottom+30))
        priority=[]
        for i,(u,v) in enumerate(choices):
            u=max(x0+w/2+1,min(x1-w/2-1,u))
            box=(u-w/2,v-h/2,u+w/2,v+h/2)
            if box[1]<y0-3 or box[3]>y1+2 or box[2]>x1+1:continue
            score=10000*sum(intersects(box,b,pad) for b in occupied)
            score+=2000*sum(intersects(box,b,1) for b in obstacles)
            score+=45*sum(crosses(box,line) for line in segs)
            if (below and v<y) or (above and v>y):score+=105
            priority.append((score+i*.45+.08*math.hypot(u-x,v-y),u,v,box,score))
        if not priority:raise ValueError('Insufficient room for value '+n.get('id')+'. Revise the canvas or labels.')
        _,u,v,box,penalty=min(priority)
        if penalty>=2000 and kind=='bar' and r['geometry']['width']>=w+3 and r['geometry']['height']>h+6 and not r.get('error_geometry'):
            vy=y+(h/2+4 if y<=r['geometry']['baseline'] else -h/2-4)
            fallback=(x-w/2,vy-h/2,x+w/2,vy+h/2)
            if not any(intersects(fallback,b,1) for b in occupied):
                u,v,box,penalty=x,vy,fallback,0
                n.set('fill','#ffffff' if contrast(r['color'])>4.5 else '#101720')
        if penalty>=2000:unresolved.append(n.get('id'))
        if kind in ('point','boxplot'):n.set('fill',r['color'] if contrast(r['color'])>=3.5 else '#1f3446')
        n.set('font-size',str(round(size,3)));n.set('x',str(u));n.set('y',str(v+size*.33));n.set('text-anchor','middle')
        if not n.get('fill')=='#ffffff' and (kind not in ('bar','zero_bar') or penalty):
            bg=ET.Element('{http://www.w3.org/2000/svg}rect',{'x':str(box[0]),'y':str(box[1]),'width':str(w),'height':str(h),'fill':'#ffffff','rx':'1'})
            ann.insert(list(ann).index(n),bg)
        occupied.append(box)
        placements.append(dict(id=n.get('id'),mark=r['mark_id'],ink_box=box,penalty=penalty))
        r['value_label_id']=n.get('id')
    layout.update(value_placements=placements,unresolved=unresolved)

def contrast(rgb):
    a=[int(rgb[i:i+2],16)/255 for i in (1,3,5)]
    return 1.05/(.05+sum(c*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4) for x,c in zip(a,[.2126,.7152,.0722])))

def audit_layout(svg,font_path,out,style,layouts):
    from .charts import transforms,apply_mat
    ctm=transforms(svg);w,h=map(float,svg.get('viewBox').split()[2:])
    boxes=[];outside=[];pairs=[];sizes=[]
    for n in svg.iter():
        if not n.tag.endswith('}text'):continue
        size=float(n.get('font-size','11'));sizes.append(size)
        rows=list(n) or [n];base=float(n.get('y','0'))
        for i,line in enumerate(rows):
            base+=float(line.get('dy','0'))
            x,y=apply_mat(ctm(n),(float(line.get('x',n.get('x','0'))),base))
            width=measure(font_path,line.text or '',size)
            x-=width*{'middle':.5,'end':1}.get(n.get('text-anchor'),0)
            rect=(x,y-size*.84,x+width,y+size*.21)
            if min(rect[:2])<-1 or rect[2]>w+1 or rect[3]>h+1:outside.append(n.get('id'))
            boxes.append((n.get('id'),rect))
    active=[]
    for key,rect in sorted(boxes,key=lambda item:item[1][0]):
        active=[(k,b) for k,b in active if b[2]>rect[0]]
        for k,b in active:
            if k!=key and intersects(rect,b,-.45):pairs.append((k,key))
        active.append((key,rect))
    unresolved=[k for v in layouts.values() for k in v['unresolved']]
    dump(out/'layout_audit.json',dict(style=style,text_lines=len(boxes),min_font_pt=round(min(sizes)*72/(25.4*4),3),text_intersections=pairs,
        outside=outside,unresolved=unresolved,panels=layouts,method='Font-metric estimates before export. Inspect actual PDF and PNG.'))

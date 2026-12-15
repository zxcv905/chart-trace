"""Check painted labels, intervals and cross-references against a fresh table read."""
import math
from .core import check

def index(mapping,svg):
    by_mark={};by_cell={}
    reverse={r['data_key']:[] for r in mapping['records']}
    for n in svg.iter():
        k=n.get('id')
        if not k:continue
        keys=[n.get('data-from'),n.get('data-to')] if n.get('data-mark')=='segment' else [n.get('data-key')]
        if not keys[0]:continue
        if k in by_mark:raise ValueError('Non-unique mark ID '+k)
        by_mark[k]=keys
        for key in keys:reverse[key].append(k)
    for r in mapping['records']:
        for cell in r['cells'].values():
            key='|'.join((r['source_id'],r['sheet'],cell['cell']))
            by_cell.setdefault(key,{}).update(dict.fromkeys(reverse[r['data_key']]))
    mapping.update(mark_to_data_keys=by_mark,mark_to_data_key={k:v[0] for k,v in by_mark.items() if len(v)==1},
        source_cell_to_marks={k:list(v) for k,v in by_cell.items()})

def audit_links(mapping,svg):
    copy={'records':mapping['records']}
    index(copy,svg)
    errors=[]
    for key in ('mark_to_data_keys','mark_to_data_key','source_cell_to_marks'):
        if copy[key]!=mapping.get(key):errors.append(key)
    for r in copy['records']:
        for role in ('mark_id','value_label_id','missing_indicator_id','error_mark_id'):
            if r.get(role) and copy['mark_to_data_keys'].get(r[role])!=[r['data_key']]:errors.append(r[role])
    for s in mapping['segments']:
        if copy['mark_to_data_keys'].get(s['segment_id'])!=[s['from'],s['to']]:errors.append(s['segment_id'])
    return [check('bidirectional cell and segment links',not errors,errors)]

def audit_ticks(pi,channel,panel,nodes,fresh,mapping):
    from .charts import fmt,axis_map
    key=panel['id'];stored=mapping['axes'][key][channel]
    bad=[name for name,value in fresh.items() if stored.get(name)!=value]
    cat=fresh['scale']=='category'
    vals=fresh['domain' if cat else 'ticks']
    a,b=fresh['range']
    prefix=f'p{pi}-{channel}-tick-'
    if sum(k.startswith(prefix) for k in nodes)!=2*len(vals):bad.append('tick count')
    for j,v in enumerate(vals):
        tick=nodes.get(prefix+str(j));txt=nodes.get(prefix+'label-'+str(j))
        value=str(v) if cat else fmt(v)
        pos=a+(b-a)*(j+.5)/len(vals) if cat else axis_map(v,fresh)
        if tick is None or txt is None or ''.join(''.join(txt.itertext()).split())!=''.join(value.split()) or \
            tick.get('data-category' if cat else 'data-value')!=value or \
            abs(float(tick.get(channel+'1'))-pos)>.002 or abs(float(txt.get(channel))-pos-(3 if channel=='y' else 0))>.002:
            bad.append(j)
    return [check('visible ticks, domain and order: '+key+'/'+channel,not bad,bad)]

def audit_panel(panel,pi,mapping,nodes,ycal,ctm,apply_mat,invert):
    key=panel['id'];bad=[]
    stored={r['data_key']:r for r in mapping['records']}
    def pt(node,x,y):return apply_mat(ctm(node),(x,y))
    def match(node,x,y,value,center):
        X,Y=pt(node,x,y)
        target=ycal[1]+ycal[0]*(math.log10(value) if panel['y_scale']=='log' else value)
        return abs(Y-target)<=.002 and abs(X-center)<=.002
    for r in panel['records']:
        k=r['data_key'];m=stored.get(k,{})
        if any(r.get(s)!=m.get(s) for s in ('q1','q3','n','series_id','symbol')):bad.append(k)
        if r['status']=='missing' and r['x'] is not None:
            flag=nodes.get(m.get('missing_indicator_id'))
            if flag is None or flag.text!='NA':bad.append(k+' NA')
        if r['status']!='observed':continue
        if r['lower'] is None:
            if m.get('error_mark_id'):bad.append(k+' unexpected interval')
            continue
        try:
            mark=nodes[m['mark_id']]
            if mark.get('cx'):x=float(mark.get('cx'))
            elif mark.get('x1'):x=(float(mark.get('x1'))+float(mark.get('x2')))/2
            else:x=float(mark.get('x'))+float(mark.get('width'))/2
            center=pt(mark,x,0)[0]
            for part in ('lower','upper'):
                cap=nodes[m['error_mark_id']+'-'+part]
                same=cap.get('data-key')==k and cap.get('y1')==cap.get('y2') and float(cap.get('x2'))>float(cap.get('x1'))
                if not same or not match(cap,(float(cap.get('x1'))+float(cap.get('x2')))/2,float(cap.get('y1')),r[part],center):bad.append(k+' '+part)
            if panel['kind']=='boxplot':
                box=nodes[m['mark_id']+'-iqr']
                x=float(box.get('x'))+float(box.get('width'))/2;y=float(box.get('y'));h=float(box.get('height'))
                q=[r['q1'],r['q3']] if panel.get('y_reverse') else [r['q3'],r['q1']]
                if box.get('data-key')!=k or not match(box,x,y,q[0],center) or not match(box,x,y+h,q[1],center):bad.append(k+' IQR')
        except (KeyError,TypeError,ValueError) as exc:bad.append(k+' '+str(exc))
    pairs=[]
    if panel['kind']=='line':
        cats=mapping['axes'][key]['x']['domain'] if panel['x_scale']=='category' else []
        for e in panel['encoding']:
            rows=[r for r in panel['records'] if r['series_value']==e['value']]
            if panel.get('line_order')=='x':
                rows.sort(key=lambda r:(cats.index(r['x']) if r['x'] in cats else r['x'] or 0,r['row']))
            pairs.extend((a['data_key'],b['data_key']) for a,b in zip(rows,rows[1:]) if a['status']==b['status']=='observed')
    drawn=[(s['from'],s['to']) for s in mapping['segments'] if s['panel_id']==key]
    return [check('source intervals, sample counts and missing indicators: '+key,not bad,bad),
            check('all and only consecutive observed pairs: '+key,sorted(drawn)==sorted(pairs),{'expected':len(pairs),'found':len(drawn)})]

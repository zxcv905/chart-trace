"""Export a plain, spreadsheet-safe, mark-by-mark reconstruction of rendered series."""
import csv,json,math,re
from grounding import write,need
def safe(x):
    if x is None:return ''
    if type(x) in (int,float):return x
    s=str(x).replace('\n',' ').replace('\r',' ').replace('\t',' ')
    if re.match(r'\s*[=+@-]',s) and not re.fullmatch(r'[-+]?\d+(\.\d+)?([eE][-+]?\d+)?',s):s="'"+s
    return s
def audit(ir,out,nodes):
    if ir['mode']!='chart' or not (out/'data_map.json').exists():return
    rec=json.loads((out/'data_map.json').read_text('utf8')).get('records',[])
    panels={v.get('id'):v for v in ir['chart'].get('panels',[])}
    review=[];groups={};anchors={}
    with (out/'series.tsv').open('w',encoding='utf-8-sig',newline='') as f:
        target=csv.writer(f,delimiter='\t')
        target.writerow(['panel','series','source','sheet','cell','x_raw','source_raw','corrected_raw','display','unit','state','lower','upper','interval','n','svg_id'])
        for r in rec:
            p=r.get('panel_id','');series=r.get('series_label') or r.get('category') or r.get('series_value') or ''
            y=r.get('y_value',r.get('y'));unit=r.get('units',{}).get('y',r.get('unit'))
            group=groups.setdefault((p,series),dict(panel=p,series=series,unit=unit,zero=0,missing=0,observed=0,states={},points=[]))
            need(group['unit']==unit,'mixed units within one series '+str(series))
            status=r.get('status')
            group['states'][status]=group['states'].get(status,0)+1
            cell=r.get('cells',{}).get('y',{})
            mid=r.get('mark_id') or r.get('missing_indicator_id')
            if mid:need(mid in nodes,'mark missing in final file '+mid)
            if y is not None:
                need(math.isfinite(float(y)),'invalid plotted magnitude')
                group['observed']+=1
                if y==0:group['zero']+=1
                if mid:group['points'].append((y,mid))
            elif status in ('missing','na','NA'):group['missing']+=1
            if mid and mid in anchors and anchors[mid]!=r['data_key']:review.append({'mark':mid,'issue':'shared mark'})
            if mid:anchors[mid]=r['data_key']
            lo,hi=r.get('lower_value'),r.get('upper_value')
            interval=panels.get(p,{}).get('interval_label')
            if (lo is None)!=(hi is None):review.append({'mark':mid,'issue':'one-sided bounds'})
            if lo is not None and hi is not None:
                need(lo<=hi,'reversed interval at '+str(mid))
                if not interval:review.append({'mark':mid,'issue':'verify meaning of uncertainty'})
            target.writerow(list(map(safe,[p,series,r.get('source_id'),r.get('sheet'),cell.get('cell'),r.get('x_raw',r.get('x')),cell.get('source_raw_value',cell.get('raw',r.get('y_raw'))),r.get('y_raw'),y,unit,status,lo,hi,interval,r.get('n'),mid])))
    for g in groups.values():
        seq=g.pop('points')
        for key,fn in [('min',min),('max',max)]:
            if seq:
                y=fn(v for v,_ in seq)
                g[key]=dict(value=y,marks=[m for v,m in seq if v==y])
    write(out/'series.json',dict(groups=list(groups.values()),review=review,rows=len(rec)))

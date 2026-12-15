"""Long-table heatmaps without aggregation or imputation."""
import math
from xml.etree import ElementTree as ET
from quality import check,need,save,read,digest
from lib.table import load_table,numeric

def inspect_plan(ir,out):
    if ir['mode']!='chart':return []
    c=ir['chart'];p=c['panels']
    if any(x.get('kind')=='heatmap' for x in p):
        need(len(p)==1 and not c.get('data_edits') and not ir.get('revision_of'),'one heatmap per figure. Provide updated source directly for heatmaps')
        need(p[0].get('unit') and p[0].get('row_column'),'heatmap needs unit and row_column')
        need(not any(p[0].get(k) for k in ('lower_column','upper_column','series_column','wide_columns','n_column','symbol_column','filters','where','x_reverse','y_reverse','x_conversion','y_conversion')) and not any(c.get(k) for k in ('style','series','share_x','share_y')),'heatmap requires original unfiltered units and explicit category orders')
    return []
def inspect_svg(ir,nodes,out):return []

def records(ir,root):
    chart=ir['chart'];p=chart['panels'][0]
    source=next(s for s in ir['sources'] if s['id']==p['source_id'])
    table=load_table(source,root,p.get('sheet'),p.get('header_row',1))
    a,b,c=p['x_column'],p['row_column'],p['y_column']
    need(len({a,b,c})==3 and {a,b,c}<=set(table['columns']),'invalid or duplicate heatmap columns')
    data={};xs=[];ys=[];observed=[]
    for row in table['rows']:
        r=row['values'];x,y=r[a],r[b]
        need(x.strip() and y.strip(),'missing heatmap category')
        need((x,y) not in data,'duplicate heatmap coordinates. Do not infer a mean')
        if x not in xs:xs.append(x)
        if y not in ys:ys.append(y)
        val=numeric(r[c],chart.get('missing_tokens',['','NA']),row['cells'][c])
        if val is not None:observed.append(val)
        data[x,y]=dict(row=row['row'],source_id=source['id'],sheet=table['sheet'],x=x,category=y,y=val,y_raw=r[c],unit=p['unit'],
                       data_key=source['id']+'|'+table['sheet']+'|'+row['cells'][c],status='observed' if val is not None else 'missing',
                       cells={role:dict(column=name,cell=row['cells'][name],raw=r[name]) for role,name in [('x',a),('category',b),('y',c)]})
    def order(key,vals):
        chosen=p.get(key,vals)
        need(len(chosen)==len(vals) and set(chosen)==set(vals),'category order must include every value once')
        return chosen
    xs=order('x_order',xs);ys=order('row_order',ys)
    need(len(xs)*len(ys)<=625 and observed,'empty or oversized heatmap')
    lo,hi=p.get('domain',[min(observed),max(observed)])
    need(math.isfinite(lo) and math.isfinite(hi) and lo<=min(observed)<=max(observed)<=hi and lo<hi,'domain must contain all observations and be non-degenerate')
    return p,xs,ys,lo,hi,data

def colors(v,lo,hi):
    if v is None:return '#e4e8ec','#384454'
    t=(v-lo)/(hi-lo)
    stops=[(237,247,245),(103,191,177),(21,115,121),(14,52,83)]
    i=min(2,int(t*3));s=t*3-i
    rgb=tuple(round(a*(1-s)+b*s) for a,b in zip(stops[i],stops[i+1]))
    def luminance(triple):
        c=[x/255 for x in triple]
        return sum(w*(x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4) for w,x in zip((.2126,.7152,.0722),c))
    lum=luminance(rgb)
    return '#%02x%02x%02x'%rgb,('#ffffff' if 1.05/(lum+.05)>(lum+.05)/.05 else '#000000')

def layout(ir,root):
    p,xs,ys,lo,hi,data=records(ir,root)
    W,H=ir['canvas']['width_mm']*4,ir['canvas']['height_mm']*4
    x0=.22*W;y0=87;dx=(W-x0-20)/len(xs);dy=(H-177)/len(ys)
    need(dx>=32 and dy>=24 and W>360,'increase heatmap canvas for readable cells')
    return p,xs,ys,lo,hi,data,W,H,x0,y0,dx,dy

def render_heat(ir,root,out):
    from lib.graphics import _font
    from lib.charts import tag,elem
    from PIL import ImageFont
    p,xs,ys,lo,hi,data,W,H,x0,y0,dx,dy=layout(ir,root)
    title=ir['title'];unit=p['unit'];legend=p.get('value_label',p['y_column'])+' ('+unit+')'
    note='NA = missing value     -- = no record' if not str(ir['canvas'].get('language','')).startswith('zh') else 'NA  缺失值      --  无记录'
    family,path,font=_font(' '.join(xs+ys+[title,legend,p['x_label'],p['y_label'],'NA 0123456789.-',note]),ir['canvas'].get('font_family','DejaVu Sans'))
    face=ImageFont.truetype(path,size=100)
    svg=ET.Element(tag('svg'),dict(width=f'{W/4:g}mm',height=f'{H/4:g}mm',viewBox=f'0 0 {W:g} {H:g}'))
    layers=[elem(svg,'g',id='layer-'+key) for key in ('background','cells','labels','legend')]
    bg,marks,labels,scale=layers
    elem(bg,'rect',x=0,y=0,width=W,height=H,fill='#ffffff')
    def txt(group,id,v,x,y,size,width,anchor='middle',fill='#112e42',bold=False):
        length=face.getlength(str(v))/100
        size=min(size,width/max(.01,length*1.07))
        need(size>=9,'text too long in '+id)
        elem(group,'text',id=id,x=x,y=y,font_family=family,text_anchor=anchor,font_size=size,font_weight='bold' if bold else 'normal',fill=fill,text=v)
    txt(labels,'figure-title',title,20,29,19,W-40,'start',bold=True)
    txt(labels,'row-axis',p['y_label'],x0-12,76,12,x0-22,'end')
    txt(labels,'col-axis',p['x_label'],x0+len(xs)*dx/2,53,12,W-x0-25)
    records_out=[];mark_map={};cell_map={};absent=[]
    for i,x in enumerate(xs):txt(labels,f'column-{i}',x,x0+dx*(i+.5),76,13,dx-6,bold=True)
    for j,y in enumerate(ys):
        txt(labels,f'row-{j}',y,x0-12,y0+dy*(j+.5)+4,13,x0-22,'end',bold=True)
        for i,x in enumerate(xs):
            row=data.get((x,y));mid=f'cell-{j}-{i}';left=x0+i*dx;top=y0+j*dy
            color,fore=colors(row['y'] if row else None,lo,hi)
            label=(row['y_raw'] if row['y'] is not None else 'NA') if row else '--'
            elem(marks,'rect',id=mid,x=left+1,y=top+1,width=dx-2,height=dy-2,fill=color if row else '#f6f8fa',data_key=row['data_key'] if row else None)
            txt(labels,mid+'-label',label,left+dx/2,top+dy/2+5,min(17,dy*.47),dx-8,fill=fore,bold=True)
            if not row:absent.append(dict(x=x,row=y,id=mid));continue
            row.update(mark_id=mid,fill=color)
            records_out.append(row);mark_map[mid]=row['data_key']
            for z in row['cells'].values():cell_map.setdefault('|'.join([row['source_id'],row['sheet'],z['cell']]),[]).append(mid)
    txt(scale,'legend-title',legend,20,H-57,13,.4*W,'start',bold=True)
    left=.48*W;width=W-left-20
    for i in range(40):
        v=lo+(hi-lo)*i/39
        elem(scale,'rect',id=f'scale-{i}',x=left+i*width/40,y=H-68,width=width/40+.15,height=11,fill=colors(v,lo,hi)[0])
    for i,v in enumerate([lo,(lo+hi)/2,hi]):txt(scale,f'legend-{i}',f'{v:g}',left+i*width/2,H-41,11,width/3,['start','middle','end'][i])
    txt(scale,'legend-missing',note,20,H-16,11,W-40,'start')
    ET.ElementTree(svg).write(out/'figure.svg',encoding='utf-8',xml_declaration=True)
    save(out/'data_map.json',dict(records=records_out,mark_to_data_key=mark_map,source_cell_to_marks=cell_map,absent=absent,domain=[lo,hi],unit=unit,font=font,figure_sha256=digest(out/'figure.svg'),statistics='none'))
    return dict(checks=[check('heatmap categories and domain',True)],changes=[dict(change='Drew source-bound cells with distinct missing and absent states')])

def verify_heat(ir,root,out):
    from lib.core import safe_svg
    p,xs,ys,lo,hi,data,W,H,x0,y0,dx,dy=layout(ir,root)
    svg=safe_svg(out/'figure.svg');nodes={n.get('id'):n for n in svg.iter() if n.get('id')}
    mapping=read(out/'data_map.json');errors=[]
    for j,y in enumerate(ys):
        for i,x in enumerate(xs):
            row=data.get((x,y));key=f'cell-{j}-{i}'
            n=nodes[key]
            expected=(row['y_raw'] if row['y'] is not None else 'NA') if row else '--'
            fill=colors(row['y'],lo,hi)[0] if row else '#f6f8fa'
            if nodes[f'row-{j}'].text!=y or nodes[f'column-{i}'].text!=x or nodes[key+'-label'].text!=expected or n.get('fill')!=fill:errors.append([key,'encoding'])
            if any(abs(float(n.get(k))-v)>.01 for k,v in [('x',x0+i*dx+1),('y',y0+j*dy+1),('width',dx-2),('height',dy-2)]):errors.append([key,'geometry'])
            if row and mapping['mark_to_data_key'].get(key)!=row['data_key']:errors.append([key,'cell reference'])
    if nodes['legend-title'].text!=p.get('value_label',p['y_column'])+' ('+p['unit']+')':errors.append(['legend','unit'])
    return [check('heatmap reopen, row, column, numeric labels, missing state, colour and geometry',not errors,errors),check('no unaccounted SVG changes',digest(out/'figure.svg')==mapping['figure_sha256'])]

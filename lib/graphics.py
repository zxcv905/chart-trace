"""Editable scientific SVG and strict, offline SVG-derived vector export.

Independently implemented. The Matplotlib adapter deliberately supports a small
SVG grammar; unsupported visual content fails instead of disappearing silently.
"""
import copy
import importlib
import json
import math
import re
import shutil
import subprocess
import warnings
import xml.etree.ElementTree as ET
from pathlib import Path

SVG = 'http://www.w3.org/2000/svg'
ET.register_namespace('', SVG)


def tag(name):
    return '{' + SVG + '}' + name


def local(name):
    return name.rsplit('}', 1)[-1]


def element(parent, name, **attrs):
    text = attrs.pop('_text', None)
    node = ET.SubElement(parent, tag(name), {k.replace('_', '-'): str(v) for k, v in attrs.items() if v is not None})
    if text is not None:
        node.text = str(text)
    return node


def safe_svg(path):
    # A single shared parser is used before editing, indexing AND rendering.
    try:
        from .core import safe_svg as parse
    except ImportError:
        from core import safe_svg as parse
    return parse(path)


def _font(text, requested='DejaVu Sans'):
    from matplotlib import font_manager
    from fontTools.ttLib import TTFont
    requested = requested.split(',')[0].strip(' \"\'')
    candidates = [requested, 'DejaVu Sans', 'Arial', 'Noto Sans CJK SC', 'Noto Sans CJK JP', 'Droid Sans Fallback', 'Microsoft YaHei', 'SimHei', 'SimSun']
    needs = {ord(c) for c in text if not c.isspace()}
    tried = []
    for family in dict.fromkeys(candidates):
        try:
            path = font_manager.findfont(font_manager.FontProperties(family=family), fallback_to_default=False)
            with TTFont(path, fontNumber=0, lazy=True) as font:
                cmap = font.getBestCmap() or {}
                internal_names = sorted({n.toUnicode() for n in font['name'].names if n.nameID in {1,4,6}}) if 'name' in font else []
            missing = sorted(needs - set(cmap))
            tried.append({'family': family, 'path': path, 'internal_names': internal_names, 'missing_codepoints': missing})
            if not missing:
                internal = next((n for n in internal_names if n and 'Regular' not in n), internal_names[0] if internal_names else family)
                return family, path, {'requested': requested, 'svg_family_selector': family, 'actual': internal,
                                      'substituted': internal != requested,
                                      'collection_face': 0 if str(path).lower().endswith(('.ttc','.otc')) else None,
                                      'collection_note': 'Only face 0 can be guaranteed by the strict fallback; internal names and pdffonts are authoritative.' if str(path).lower().endswith(('.ttc','.otc')) else None,
                                      'font_path': path, 'glyphs_checked': len(needs), 'missing_codepoints': []}
        except Exception:
            continue
    raise ValueError('No installed font covers all labels; font attempts: ' + json.dumps(tried, ensure_ascii=False))


def _wrap(text, width, size, font_path):
    from PIL import ImageFont
    font = ImageFont.truetype(font_path, size=100)
    # Measurement at 100 SVG units avoids rounding small font sizes.
    lines = []
    for paragraph in str(text).split('\n'):
        line = ''
        tokens = paragraph.split(' ') if ' ' in paragraph else list(paragraph)
        spacer = ' ' if ' ' in paragraph else ''
        for token in tokens:
            if font.getlength(token) / 100 * size > width:
                if line:
                    lines.append(line + spacer)
                    line = ''
                piece = ''
                for char in token:
                    if piece and font.getlength(piece+char) / 100 * size > width:
                        lines.append(piece)
                        piece = char
                    else:
                        piece += char
                line = piece
                continue
            trial = line + (spacer if line else '') + token
            if line and font.getlength(trial) / 100 * size > width:
                lines.append(line + spacer)
                line = token
            else:
                line = trial
        lines.append(line)
    return lines


def render(ir, input_dir, out_dir):
    """Render mechanism/schematic IR. Coordinates, when supplied, are SVG units."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    canvas = ir.get('canvas', {})
    width = float(canvas.get('width_mm', 170)) * 4
    height = float(canvas.get('height_mm', 100)) * 4
    entities = ir.get('entities', [])
    relations = ir.get('relations', [])
    groups = ir.get('groups', [])
    if any(g.get('parent_id') or g.get('group_id') for g in groups):
        raise ValueError('Nested groups require explicit custom SVG or a containment-aware renderer; no sibling reinterpretation')
    all_text = '\n'.join(str(x.get('label', '')) for x in entities + groups) + '\n' + '\n'.join(str(x.get('qualifier', '')) for x in relations)
    all_text += '\nActivationInhibitionAssociationCorrelationUnassigned localization' + str(ir.get('title', ''))
    family, font_path, font_report = _font(all_text, canvas.get('font_family', 'DejaVu Sans'))
    root = ET.Element(tag('svg'), {'width': f'{width / 4:g}mm', 'height': f'{height / 4:g}mm', 'viewBox': f'0 0 {width:g} {height:g}'})
    element(root, 'title', _text=ir.get('title', 'Source-linked scientific schematic'))
    defs = element(root, 'defs', id='definitions')
    for name, shape in [('arrow', 'M0 0 L8 4 L0 8 Z'), ('inhibit', 'M7 0 L7 10')]:
        marker = element(defs, 'marker', id='symbol-' + name, markerWidth=10, markerHeight=10, refX=8 if name == 'arrow' else 7, refY=4 if name == 'arrow' else 5, orient='auto', markerUnits='userSpaceOnUse')
        element(marker, 'path', d=shape, fill='#334155' if name == 'arrow' else 'none', stroke='#334155', stroke_width=2)
    layers = {n: element(root, 'g', id='layer-' + n) for n in ['background', 'groups', 'edges', 'nodes', 'labels', 'legends']}
    element(layers['background'], 'rect', id='canvas-background', x=0, y=0, width=width, height=height, fill='#ffffff')
    labels_layer = layers['labels']
    labels_layer.set('font-family', family)
    labels_layer.set('fill', '#172033')
    labels_layer.set('font-size', '14')
    labels_layer.set('text-anchor', 'middle')
    margin = 24
    top = 40 if ir.get('title') else 25
    if ir.get('title'):
        element(labels_layer, 'text', id='figure-title', x=margin, y=22, text_anchor='start', font_size=15, font_weight='bold', _text=ir['title'])
    kinds = list(dict.fromkeys(str(r.get('kind', 'unknown')) for r in relations))
    legend_rows = math.ceil(len(kinds) / 2)
    bottom = height - 26 - legend_rows * 24
    ungrouped = [e for e in entities if not e.get('group_id')]
    group_width = width - 2 * margin - (width * .23 if groups and ungrouped else 0)
    group_boxes = {}
    boxes = {}
    gap = 15
    if groups:
        band_height = (bottom - top - gap * (len(groups) - 1)) / len(groups)
        for index, group in enumerate(groups):
            box = (margin, top + index * (band_height + gap), group_width, band_height)
            if all(k in group for k in ('x', 'y', 'width', 'height')):
                box = tuple(float(group[k]) for k in ('x', 'y', 'width', 'height'))
            group_boxes[group['id']] = box
            x, y, w, h = box
            element(layers['groups'], 'rect', id=group['id'], x=x, y=y, width=w, height=h, rx=10, fill=group.get('fill', '#f3f7fb'), stroke='#94a3b8', stroke_width=1.2, data_evidence=','.join(group.get('evidence_ids', [])))
            element(labels_layer, 'text', id=group['id'] + '-label', x=x+10, y=y+19, text_anchor='start', font_size=12, fill='#475569', _text=group.get('label', group['id']))
    buckets = [(g['id'], [e for e in entities if e.get('group_id') == g['id']]) for g in groups]
    if ungrouped:
        buckets.append((None, ungrouped))
    for group_id, nodes in buckets:
        if group_id:
            x, y, w, h = group_boxes[group_id]
            y += 20
            h -= 20
        elif groups:
            x, y, w, h = margin + group_width + gap, top, width - 2*margin - group_width - gap, bottom - top
            element(layers['groups'], 'rect', id='unassigned-display-region', x=x, y=y, width=w, height=h, rx=8, fill='#faf8fc', stroke='#c4b5d0', stroke_width=1, stroke_dasharray='4 3')
            caption = ir.get('unassigned_label', 'Localization unassigned' if ir.get('mode') == 'mechanism' else 'Unassigned')
            element(labels_layer, 'text', id='ungrouped-caption', x=x+w/2, y=y+16, font_size=10, _text=caption)
            if ir.get('mode') == 'mechanism':
                element(labels_layer, 'text', id='ungrouped-display-note', x=x+w/2, y=y+31, font_size=9, _text='Display only')
                element(labels_layer, 'text', id='ungrouped-spatial-note', x=x+w/2, y=y+44, font_size=9, _text='No spatial assignment')
            y += 24
            h -= 24
        else:
            x, y, w, h = margin, top, width-2*margin, bottom-top
        cols = max(1, min(len(nodes), int(w / 120)))
        rows = max(1, math.ceil(len(nodes) / cols))
        for index, node in enumerate(nodes):
            col, row = index % cols, index // cols
            bw = min(106, w / cols - 20)
            label = str(node.get('label', node['id']))
            size = float(node.get('font_size', 15))
            lines = _wrap(label, bw - 14, size, font_path)
            bh = max(42, len(lines)*size*1.2+14)
            cx = x + (col+.5)*w/cols
            cy = y + (row+.5)*h/rows
            bx, by = cx-bw/2, cy-bh/2
            bx, by = float(node.get('x', bx)), float(node.get('y', by))
            bw, bh = float(node.get('width', bw)), float(node.get('height', bh))
            lines = _wrap(label, bw-14, size, font_path)
            boxes[node['id']] = (bx, by, bw, bh)
            kind = node.get('kind', '')
            shape = 'ellipse' if kind in {'protein', 'receptor', 'complex', 'small_molecule'} else 'rect'
            attrs = {'id': node['id'], 'fill': node.get('fill', '#ffffff'), 'stroke': '#1e5678', 'stroke_width': 1.7, 'data_evidence': ','.join(node.get('evidence_ids', []))}
            if shape == 'ellipse':
                element(layers['nodes'], shape, cx=bx+bw/2, cy=by+bh/2, rx=bw/2, ry=bh/2, **attrs)
            else:
                element(layers['nodes'], shape, x=bx, y=by, width=bw, height=bh, rx=5, **attrs)
            text_node = element(labels_layer, 'text', id=node['id']+'-label', x=bx+bw/2, y=by+bh/2-(len(lines)-1)*size*.6+size*.35, font_size=size)
            for i, line in enumerate(lines):
                element(text_node, 'tspan', x=bx+bw/2, dy=0 if i==0 else size*1.2, _text=line)
    def anchor(box, other):
        x,y,w,h=box
        cx,cy=x+w/2,y+h/2
        ox,oy=other[0]+other[2]/2,other[1]+other[3]/2
        dx,dy=ox-cx,oy-cy
        scale=min((w/2)/abs(dx) if dx else math.inf,(h/2)/abs(dy) if dy else math.inf)
        return cx+dx*scale,cy+dy*scale
    edge_paths = {}
    for index, rel in enumerate(relations):
        source, target = boxes[rel['source']], boxes[rel['target']]
        start, end = anchor(source,target), anchor(target,source)
        kind = rel.get('kind', 'unknown')
        if kind in {'inhibit','inhibition','negative_influence'}:
            length=math.hypot(end[0]-start[0],end[1]-start[1])
            if length: end=(end[0]-(end[0]-start[0])/length*6,end[1]-(end[1]-start[1])/length*6)
        path = f'M{start[0]:g} {start[1]:g} L{end[0]:g} {end[1]:g}'
        label_x,label_y=(start[0]+end[0])/2,(start[1]+end[1])/2-10
        if rel['source'] == rel['target']:
            x,y,w,h=source
            path=f'M{x+w*.7:g} {y:g} C{x+w+32:g} {y-52:g} {x-32:g} {y-52:g} {x+w*.3:g} {y:g}'
            label_x,label_y=x+w/2,y-35
        elif abs(start[1]-end[1]) < 12:
            intermediates = [b for n,b in boxes.items() if n not in {rel['source'],rel['target']} and min(start[0],end[0])<b[0]+b[2]/2<max(start[0],end[0]) and b[1]-8<start[1]<b[1]+b[3]+8]
            if intermediates:
                lane=max(b[1]+b[3] for b in intermediates)+22
                path=f'M{start[0]:g} {start[1]:g} C{start[0]:g} {lane:g} {end[0]:g} {lane:g} {end[0]:g} {end[1]:g}'
                label_y=lane-3
        attrs={'id':rel['id'],'d':path,'fill':'none','stroke':'#334155','stroke_width':1.8,'data_source':rel['source'],'data_target':rel['target'],'data_kind':kind,'data_evidence':','.join(rel.get('evidence_ids',[]))}
        if kind in {'inhibit','inhibition','negative_influence'}:
            attrs['marker_end']='url(#symbol-inhibit)'
        elif kind in {'correlation','unknown','conditional'}:
            attrs['stroke_dasharray']='5 4'
        elif rel.get('directed',True) and kind not in {'association','bind','binding','association/bind'}:
            attrs['marker_end']='url(#symbol-arrow)'
            if kind=='transport': attrs['stroke_dasharray']='7 3'
        element(layers['edges'],'path',**attrs)
        edge_paths[rel['id']]=path
        if rel.get('qualifier'):
            label=str(rel['qualifier'])
            from PIL import ImageFont
            label_width=ImageFont.truetype(font_path,size=100).getlength(label)/100*11
            element(layers['labels'],'rect',id=rel['id']+'-qualifier-background',x=label_x-label_width/2-4,y=label_y-11,width=label_width+8,height=15,rx=2,fill='white',stroke='none')
            element(labels_layer,'text',id=rel['id']+'-qualifier',x=label_x,y=label_y,font_size=11,_text=label)
    legend_terms={'activate':'Activation','activation':'Activation','inhibit':'Inhibition','inhibition':'Inhibition','association':'Association','bind':'Association','binding':'Association','correlation':'Correlation (noncausal)','transport':'Transport','sequence':'Sequence','modify':'Modification','unknown':'Unknown relation'}
    for i,kind in enumerate(kinds):
        x=margin+(i%2)*(width-2*margin)/2
        y=bottom+23+(i//2)*24
        attrs={'id':'legend-symbol-'+str(i),'d':f'M{x:g} {y:g} H{x+38:g}','fill':'none','stroke':'#334155','stroke_width':1.8}
        if kind in {'inhibit','inhibition'}: attrs['marker_end']='url(#symbol-inhibit)'
        elif kind in {'correlation','unknown','conditional'}: attrs['stroke_dasharray']='5 4'
        elif kind not in {'association','bind','binding','association/bind'}:attrs['marker_end']='url(#symbol-arrow)'
        element(layers['legends'],'path',**attrs)
        element(layers['legends'],'text',id='legend-text-'+str(i),x=x+50,y=y+4,font_family=family,font_size=11,fill='#334155',_text=legend_terms.get(kind,kind))
    ET.ElementTree(root).write(out_dir/'figure.svg',encoding='utf-8',xml_declaration=True)
    overlaps=[]
    values=list(boxes.items())
    for i,(aid,a) in enumerate(values):
        for bid,b in values[i+1:]:
            if min(a[0]+a[2],b[0]+b[2])>max(a[0],b[0]) and min(a[1]+a[3],b[1]+b[3])>max(a[1],b[1]):overlaps.append([aid,bid])
    clipped=[k for k,b in boxes.items() if b[0]<0 or b[1]<0 or b[0]+b[2]>width or b[1]+b[3]>height]
    outside_groups=[]
    for node in entities:
        group_id=node.get('group_id')
        if group_id and group_id in group_boxes:
            a,b=boxes[node['id']],group_boxes[group_id]
            if a[0]<b[0] or a[1]<b[1]+20 or a[0]+a[2]>b[0]+b[2] or a[1]+a[3]>b[1]+b[3]:outside_groups.append(node['id'])
    return {'checks':[{'check':'node overlap','result':'fail' if overlaps else 'pass','detail':overlaps},{'check':'node canvas clipping','result':'fail' if clipped else 'pass','detail':clipped},{'check':'group containment geometry','result':'fail' if outside_groups else 'pass','detail':outside_groups},{'check':'font glyph coverage','result':'pass','detail':font_report}], 'layout':{'node_boxes':boxes,'group_boxes':group_boxes,'edge_paths':edge_paths,'units_per_mm':4},'font':font_report}


def _length(value, default=0):
    if value is None:return default
    text=str(value).strip()
    match=re.fullmatch(r'([-+0-9.eE]+)\s*(px|pt|mm|cm|in)?',text)
    if not match:raise ValueError('Unsupported SVG length: '+text)
    return float(match[1])*{'px':1,'pt':96/72,'mm':96/25.4,'cm':96/2.54,'in':96,None:1}[match[2]]


def dimensions(root):
    width=_length(root.get('width'))
    height=_length(root.get('height'))
    if not width or not height:raise ValueError('SVG requires explicit positive width and height')
    view=[float(x) for x in re.split(r'[ ,]+',root.get('viewBox',f'0 0 {width} {height}').strip())]
    if len(view)!=4 or view[2]<=0 or view[3]<=0:raise ValueError('Invalid SVG viewBox')
    return width/96*25.4,height/96*25.4,view


def _transform(text):
    from matplotlib.transforms import Affine2D
    transform=Affine2D()
    if not text:return transform
    matches=list(re.finditer(r'([A-Za-z]+)\s*\(([^)]*)\)',text))
    if re.sub(r'([A-Za-z]+)\s*\(([^)]*)\)','',text).strip(' ,\t\n'):raise ValueError('Invalid SVG transform')
    for match in matches:
        op=match[1];v=[float(x) for x in re.split(r'[ ,]+',match[2].strip())]
        current=Affine2D()
        if op=='translate':current.translate(v[0],v[1] if len(v)>1 else 0)
        elif op=='scale':current.scale(v[0],v[1] if len(v)>1 else v[0])
        elif op=='rotate':current.rotate_deg_around(v[1],v[2],v[0]) if len(v)==3 else current.rotate_deg(v[0])
        elif op=='matrix' and len(v)==6:current=Affine2D.from_values(*v)
        elif op=='skewX':current.skew_deg(v[0],0)
        elif op=='skewY':current.skew_deg(0,v[0])
        else:raise ValueError('Unsupported SVG transform: '+op)
        # SVG transform functions act on coordinates from right to left.
        transform=current+transform
    return transform


def _path(data):
    from fontTools.pens.basePen import BasePen
    from fontTools.svgLib.path import parse_path
    from matplotlib.path import Path as MPath
    class Pen(BasePen):
        def __init__(self):super().__init__(None);self.vertices=[];self.codes=[]
        def _moveTo(self,p):self.vertices.append(p);self.codes.append(MPath.MOVETO)
        def _lineTo(self,p):self.vertices.append(p);self.codes.append(MPath.LINETO)
        def _curveToOne(self,p1,p2,p3):self.vertices.extend([p1,p2,p3]);self.codes.extend([MPath.CURVE4]*3)
        def _qCurveToOne(self,p1,p2):self.vertices.extend([p1,p2]);self.codes.extend([MPath.CURVE3]*2)
        def _closePath(self):self.vertices.append(self.vertices[0]);self.codes.append(MPath.CLOSEPOLY)
        def _endPath(self):pass
    pen=Pen();parse_path(data,pen)
    return MPath(pen.vertices,pen.codes)


def _matplotlib_svg(root,pdf_path,png_path,dpi):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.patches import Rectangle,FancyBboxPatch,Ellipse,PathPatch
    from matplotlib.path import Path as MPath
    from matplotlib.transforms import Affine2D
    from matplotlib import font_manager
    matplotlib.rcParams['pdf.fonttype']=42
    matplotlib.rcParams['svg.fonttype']='none'
    width_mm,height_mm,view=dimensions(root)
    vx,vy,vw,vh=view
    if abs(width_mm/height_mm-vw/vh)>1e-5:raise ValueError('Fallback requires physical aspect ratio matching viewBox')
    fig=Figure(figsize=(width_mm/25.4,height_mm/25.4),dpi=dpi)
    FigureCanvasAgg(fig)
    ax=fig.add_axes([0,0,1,1]);ax.set_xlim(vx,vx+vw);ax.set_ylim(vy+vh,vy);ax.set_axis_off()
    scale=(width_mm/25.4*72)/vw
    ids={n.get('id'):n for n in root.iter() if n.get('id')}
    diagnostics=[]
    defaults={'fill':'black','stroke':'none','stroke-width':'1','font-family':'DejaVu Sans','font-size':'16','text-anchor':'start','font-weight':'normal','font-style':'normal','opacity':'1'}
    supported={'svg','g','defs','title','desc','metadata','rect','circle','ellipse','line','path','polyline','polygon','text','tspan','marker'}
    visual_attributes={'clip-path','mask','filter','fill-rule','clip-rule','vector-effect','textLength','lengthAdjust','writing-mode'}
    supported_css=set(defaults)|{'stroke-dasharray','stroke-linecap','stroke-linejoin','fill-opacity','stroke-opacity',
                                 'marker-end','marker-start','display','visibility','dominant-baseline'}
    def style_of(node,parent):
        style=dict(parent)
        style.update({local(k):v for k,v in node.attrib.items() if local(k) in defaults or local(k) in {'stroke-dasharray','stroke-linecap','stroke-linejoin','fill-opacity','stroke-opacity','marker-end','marker-start','display','visibility','dominant-baseline'}})
        for chunk in node.get('style','').split(';'):
            if ':' in chunk:
                k,v=chunk.split(':',1)
                k=k.strip()
                if k not in supported_css:
                    raise ValueError('Unsupported SVG CSS appearance property: '+k)
                style[k]=v.strip()
        bad=visual_attributes.intersection(set(node.attrib)|set(style))
        if bad:raise ValueError('Unsupported SVG appearance attributes: '+','.join(sorted(bad)))
        for key in ('fill','stroke'):
            if 'url(' in style.get(key,''):raise ValueError('SVG paint server requires another renderer')
        return style
    def draw(node,parent,transform,marker=False):
        name=local(node.tag)
        if name not in supported:raise ValueError('Unsupported SVG visual element: '+name)
        if name in {'defs','title','desc','metadata'}:return
        style=style_of(node,parent)
        if style.get('display')=='none' or style.get('visibility')=='hidden':return
        transform=_transform(node.get('transform'))+transform
        if name in {'svg','g','marker'}:
            if float(style.get('opacity','1')) != 1:
                raise ValueError('Group compositing opacity requires a full SVG renderer')
            for child in node:draw(child,style,transform,marker)
            return
        alpha=float(style.get('opacity',1))
        if style.get('fill-opacity') not in {None,'1'} or style.get('stroke-opacity') not in {None,'1'}:raise ValueError('Separate fill/stroke opacity unsupported in fallback')
        face=style.get('fill','black');face='none' if face=='none' else face
        stroke=style.get('stroke','none')
        width=_length(style.get('stroke-width','1'))*scale
        matrix=transform.get_matrix()
        sx=math.hypot(matrix[0,0],matrix[1,0]);sy=math.hypot(matrix[0,1],matrix[1,1])
        if stroke!='none':
            if abs(sx-sy)>1e-8 or abs(matrix[0,0]*matrix[0,1]+matrix[1,0]*matrix[1,1])>1e-8:
                raise ValueError('Nonuniform/sheared SVG stroke transforms require a full SVG renderer')
            width*=sx
        kw={'facecolor':face,'edgecolor':stroke,'linewidth':width,'alpha':alpha,'transform':transform+ax.transData}
        patch=None;path=None
        if name=='rect':
            x,y,w,h=(_length(node.get(k)) for k in ('x','y','width','height'))
            rx=_length(node.get('rx'));ry=_length(node.get('ry'),rx)
            if node.get('rx') and node.get('ry') and abs(rx-ry)>1e-7:raise ValueError('Unequal SVG corner radii require a full renderer')
            if rx or ry:
                patch=FancyBboxPatch((x,y),w,h,boxstyle=f'round,pad=0,rounding_size={rx or ry:g}',**kw)
            else:patch=Rectangle((x,y),w,h,**kw)
        elif name in {'circle','ellipse'}:
            cx,cy=_length(node.get('cx')),_length(node.get('cy'))
            rx=_length(node.get('r' if name=='circle' else 'rx'));ry=rx if name=='circle' else _length(node.get('ry'))
            patch=Ellipse((cx,cy),2*rx,2*ry,**kw)
        elif name=='line':
            if stroke=='none' and not style.get('marker-start') and not style.get('marker-end'):return
            path=MPath([(_length(node.get('x1')),_length(node.get('y1'))),(_length(node.get('x2')),_length(node.get('y2')))],[MPath.MOVETO,MPath.LINETO])
        elif name=='path':path=_path(node.get('d',''))
        elif name in {'polygon','polyline'}:
            values=[float(x) for x in re.split(r'[ ,\n\t]+',node.get('points','').strip())]
            if len(values)%2:raise ValueError('Invalid SVG points')
            points=list(zip(values[::2],values[1::2]));codes=[MPath.MOVETO]+[MPath.LINETO]*(len(points)-1)
            if name=='polygon':points.append(points[0]);codes.append(MPath.CLOSEPOLY)
            path=MPath(points,codes)
        elif name=='text':
            matrix=transform.get_matrix()
            if abs(matrix[0,0]-1)>1e-8 or abs(matrix[1,1]-1)>1e-8 or abs(matrix[0,1])>1e-8 or abs(matrix[1,0])>1e-8:
                raise ValueError('Scaled/rotated/sheared SVG text requires a full SVG renderer')
            if len(node) and node.text and node.text.strip():
                raise ValueError('Mixed SVG text and tspans require cursor-aware full SVG renderer')
            if len(node)>1 and any(child.get('x') is None for child in node):
                raise ValueError('Inline flowing tspans require a cursor-aware full SVG renderer')
            x,y=_length(node.get('x')),_length(node.get('y'))
            cursor=[x,y]
            def text_run(part,run_style):
                nonlocal cursor
                if part.get('x') is not None:cursor[0]=_length(part.get('x'))
                if part.get('y') is not None:cursor[1]=_length(part.get('y'))
                cursor[0]+=_length(part.get('dx'));cursor[1]+=_length(part.get('dy'))
                value=part.text or ''
                if value:
                    family,path,report=_font(value,run_style.get('font-family','DejaVu Sans'))
                    diagnostics.append(report)
                    size=_length(run_style.get('font-size',16))*scale
                    font=font_manager.FontProperties(fname=path,size=size,weight=run_style.get('font-weight','normal'),style=run_style.get('font-style','normal'))
                    baseline=run_style.get('dominant-baseline','alphabetic')
                    va={'middle':'center','central':'center','hanging':'top','text-before-edge':'top'}.get(baseline,'baseline')
                    ax.text(cursor[0],cursor[1],value,fontproperties=font,color=run_style.get('fill','black'),ha={'start':'left','middle':'center','end':'right'}.get(run_style.get('text-anchor'),'left'),va=va,alpha=alpha,transform=transform+ax.transData)
            text_run(node,style)
            for child in node:
                if local(child.tag)!='tspan':raise ValueError('Only tspan is supported inside SVG text')
                if child.get('transform'):raise ValueError('Transformed tspan unsupported')
                if child.tail and child.tail.strip():raise ValueError('Mixed SVG text tail requires full SVG renderer')
                text_run(child,style_of(child,style))
            return
        elif name=='tspan':raise ValueError('tspan outside text')
        if path is not None:
            patch=PathPatch(path,**kw)
        if patch is not None:
            dash=style.get('stroke-dasharray')
            if dash and dash!='none':patch.set_linestyle((0,tuple(float(x)*scale for x in re.split(r'[ ,]+',dash))))
            patch.set_capstyle({'square':'projecting'}.get(style.get('stroke-linecap','butt'),style.get('stroke-linecap','butt')))
            patch.set_joinstyle(style.get('stroke-linejoin','miter'))
            ax.add_patch(patch)
        if path is not None and not marker:
            for key,at_end in [('marker-end',True),('marker-start',False)]:
                ref=style.get(key)
                if not ref:continue
                match=re.fullmatch(r'url\(#([^\)]+)\)',ref)
                if not match or match[1] not in ids:raise ValueError('Unknown marker reference: '+ref)
                definition=ids[match[1]]
                if local(definition.tag)!='marker':raise ValueError('Marker reference is not marker')
                vertices=path.vertices
                if len(vertices)<2:continue
                point=vertices[-1] if at_end else vertices[0]
                neighbor=vertices[-2] if at_end else vertices[1]
                angle=math.atan2(point[1]-neighbor[1],point[0]-neighbor[0])
                orient=definition.get('orient','0')
                if orient not in {'auto','auto-start-reverse'}:angle=math.radians(float(orient))
                elif orient=='auto-start-reverse' and not at_end:angle+=math.pi
                unit_scale=_length(style.get('stroke-width',1)) if definition.get('markerUnits','strokeWidth')=='strokeWidth' else 1
                marker_transform=Affine2D().translate(-_length(definition.get('refX')),-_length(definition.get('refY'))).scale(unit_scale).rotate(angle).translate(*point)+transform
                if definition.get('viewBox'):raise ValueError('Marker viewBox unsupported in fallback')
                for child in definition:draw(child,defaults,marker_transform,True)
    draw(root,defaults,Affine2D())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        # Omit wall-clock dates so identical vector content is byte-reproducible.
        fig.savefig(pdf_path,format='pdf',dpi=dpi,metadata={'Creator':'ChartTrace SVG DOM vector adapter','CreationDate':None,'ModDate':None})
        fig.savefig(png_path,format='png',dpi=dpi)
    relevant=[str(w.message) for w in caught if 'Glyph' in str(w.message)]
    if relevant:raise ValueError('Missing font glyphs: '+'; '.join(relevant))
    fig.clear()
    return {'font_runs':diagnostics,'supported_svg_subset':True}


def export_svg(svg_path,out_dir,stem='figure',dpi=300):
    """Export actual SVG; no network, shell, placeholder or raster-only PDF."""
    svg_path=Path(svg_path);out_dir=Path(out_dir);out_dir.mkdir(parents=True,exist_ok=True)
    result={'exports':[],'checks':[],'errors':[],'renderer':None}
    pdf_path,png_path=out_dir/(stem+'.pdf'),out_dir/(stem+'.png')
    try:
        root=safe_svg(svg_path)
        width_mm,height_mm,view=dimensions(root)
        px=(round(width_mm/25.4*dpi),round(height_mm/25.4*dpi))
        try:
            import cairosvg
            cairosvg.svg2pdf(url=str(svg_path),write_to=str(pdf_path))
            cairosvg.svg2png(url=str(svg_path),write_to=str(png_path),output_width=px[0],output_height=px[1])
            result['renderer']='CairoSVG '+str(getattr(cairosvg,'__version__','unknown'))
        except ImportError:
            report=_matplotlib_svg(root,pdf_path,png_path,dpi)
            result['renderer']='Matplotlib strict SVG DOM vector adapter'
            result['adapter']=report
        except Exception as exc:
            result.setdefault('warnings',[]).append({'stage':'CairoSVG','error':str(exc),'fallback':'Matplotlib strict SVG DOM adapter'})
            report=_matplotlib_svg(root,pdf_path,png_path,dpi)
            result['renderer']='Matplotlib strict SVG DOM vector adapter'
            result['adapter']=report
        from PIL import Image,ImageChops
        with Image.open(png_path) as image:
            image.load()
            if image.size!=px:
                # Agg floors figure pixels; render at exact requested integers,
                # preserving physical dimensions in PDF and DPI in PNG metadata.
                image=image.resize(px,Image.Resampling.LANCZOS)
            image.save(png_path,dpi=(dpi,dpi))
        with Image.open(png_path) as image:
            image.load();rgb=image.convert('RGB');diff=ImageChops.difference(rgb,Image.new('RGB',rgb.size,rgb.getpixel((0,0))))
            result['checks'].append({'check':stem+' PNG actual dimensions and DPI','result':'pass' if image.size==px and all(abs(x-dpi)<1 for x in image.info.get('dpi',(0,0))) else 'fail','detail':{'pixels':image.size,'dpi':image.info.get('dpi'),'expected_pixels':px}})
            result['checks'].append({'check':stem+' preview nonuniform pixels','result':'pass' if diff.getbbox() else 'fail','detail':'Actual decoded raster; not proof of scientific correctness or readability'})
        if pdf_path.read_bytes().startswith(b'%PDF-'):
            result['exports']=[pdf_path.name,png_path.name]
        if shutil.which('pdfinfo'):
            info=subprocess.run(['pdfinfo',str(pdf_path)],capture_output=True,text=True,errors='replace',timeout=20)
            dims=re.search(r'Page size:\s*([\d.]+)\s*x\s*([\d.]+)\s*pts',info.stdout)
            passed=info.returncode==0 and bool(dims) and abs(float(dims[1])-width_mm/25.4*72)<1 and abs(float(dims[2])-height_mm/25.4*72)<1
            result['checks'].append({'check':stem+' PDF opens and page size','result':'pass' if passed else 'fail','detail':info.stdout or info.stderr})
        else:result['checks'].append({'check':stem+' PDF opens and page size','result':'not_checked','detail':'pdfinfo unavailable'})
        if shutil.which('pdffonts'):
            fonts=subprocess.run(['pdffonts',str(pdf_path)],capture_output=True,text=True,errors='replace',timeout=20)
            lines=[line for line in fonts.stdout.splitlines()[2:] if line.strip()]
            embedded=bool(lines) and all(re.search(r'\byes\s+(?:yes|no)\s+(?:yes|no)\s+\d+\s+\d+\s*$',line) for line in lines)
            detail={'stdout':fonts.stdout,'stderr':fonts.stderr}
            result['checks'].append({'check':stem+' PDF fonts embedded','result':'pass' if fonts.returncode==0 and embedded else 'fail','detail':detail})
            if fonts.stderr.strip():
                result['checks'].append({'check':stem+' PDF font parser warning','result':'not_checked','detail':fonts.stderr.strip()})
        else:result['checks'].append({'check':stem+' PDF fonts embedded','result':'not_checked','detail':'pdffonts unavailable'})
        if shutil.which('pdfimages'):
            images=subprocess.run(['pdfimages','-list',str(pdf_path)],capture_output=True,text=True,errors='replace',timeout=20)
            image_lines=[line for line in images.stdout.splitlines()[2:] if line.strip()]
            result['checks'].append({'check':stem+' PDF contains no rasterized page/image','result':'pass' if images.returncode==0 and not image_lines else 'fail',
                                     'detail':images.stdout or images.stderr})
        else:result['checks'].append({'check':stem+' PDF vector/image inspection','result':'not_checked','detail':'pdfimages unavailable'})
        result['checks'].append({'check':stem+' color space','result':'not_checked','detail':'SVG input colors are six-digit sRGB-style RGB; PDF ICC/object color space is not independently certified'})
    except Exception as exc:
        result['errors'].append({'stage':'export','error':str(exc)})
        result['checks'].append({'check':stem+' real SVG rendering','result':'fail','detail':str(exc)})
        # Failed/partial backend output is not advertised as an export.
    return result

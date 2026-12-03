import pcbnew as p, json
from pathlib import Path
w=Path(__file__).resolve().parent; b=p.LoadBoard(str(w/'design/HE60/HE60.kicad_pcb'))
def point(pt):return [round(pt.x/1e6,4),round(pt.y/1e6,4)]
def pins(f): return {a.GetPinFunction():a.GetNetname() for a in f.Pads() if a.GetNumber()}
m=pins(b.FindFootprintByReference('U4'))
rows=[]
for i in range(1,10):
 am=pins(b.FindFootprintByReference('AM'+str(i)))
 rows.append({'mux':i,'gpio':next(k for k,v in m.items() if v==am['X']), 'inputs':[int(net[2:]) if net.startswith('HE') else None for net in (am['X'+str(n)] for n in range(8))]})
assert sorted(n for r in rows for n in r['inputs'] if n)==list(range(1,70))
outline=p.SHAPE_POLY_SET();assert b.GetBoardPolygonOutlines(outline)
chain=outline.COutline(0);shape=[point(chain.CPoint(j)) for j in range(chain.PointCount())]
traces={}
for side,layer in [('top',p.F_Cu),('bottom',p.B_Cu)]:
 paths=[]
 for t in b.GetTracks():
  if isinstance(t,p.PCB_VIA) or t.GetLayer()!=layer:continue
  a1,a2=point(t.GetStart()),point(t.GetEnd());paths.append('M%.3f %.3fL%.3f %.3f'%(*a1,*a2))
 traces[side]=''.join(paths)
holes=[]
for f in b.GetFootprints():
 for pad in f.Pads():
  ds=pad.GetDrillSize()
  if min(ds.x,ds.y)>0 and max(ds.x,ds.y)>=1500000:
   holes.append([*point(pad.GetPosition()),*point(ds),round(pad.GetOrientationDegrees(),3)])
xy={i:point(b.FindFootprintByReference('HE'+str(i)).GetPosition()) for i in range(1,70)}
res={'rows':rows,'xy':xy,'outline':shape,'traces':traces,'holes':holes}
(w/'geometry.json').write_text(json.dumps(res,separators=(',',':')))
print(rows)

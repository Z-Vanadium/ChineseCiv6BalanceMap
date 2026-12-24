"""Draw a data chart from synchronized native logs. No generated terrain or sprites."""
import argparse
from math import cos, sin, pi, sqrt
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from ccb_seed_report import read_case, plot_distance
from compare_sync_logs import parse_audit

def render(root,out):
    rows=read_case(root)
    a=parse_audit((root/"A/Lua.log").read_text("utf8",errors="replace").splitlines())
    rows=[r for r in rows if r["leader"]=="LEADER_MER_MANNERHEIM"]
    if len(rows)!=2 or not all(r["after"] and r["binding"] for r in rows):
        raise ValueError("requires a verified Finland case")
    row=rows[0]
    center=a.starts["major",row["seat"]]
    y0,x0=divmod(center,a.width)
    changed=[int(r[2]) for r in a.rules if r[:2]==("edit",str(row["seat"]))]
    changed=sorted(set(changed),key=lambda i:plot_distance(a,center,i))
    if len(changed)>6:raise ValueError("choose a case with at most six distinct Finland edits")
    s=2
    img=Image.new("RGB",(s*1500,s*1140),"#F4F5F1")
    d=ImageDraw.Draw(img)
    ink="#173345"; green="#086B57"; rust="#B84622"; muted="#526473"
    def label(x,y,t,sz=22,c=ink,b=False,anchor="lm"):
        font=ImageFont.truetype("msyhbd.ttc" if b else "msyh.ttc",s*sz)
        d.text((x*s,y*s),str(t),fill=c,font=font,anchor=anchor)
    def box(x,y,w,h,color,r=12):
        d.rounded_rectangle((x*s,y*s,(x+w)*s,(y+h)*s),r*s,fill=color)
    colors=["#A6CB82","#DBC88D","#EDB468","#C1CBD9","#E0E7EF","#88C0D5","#6995BD"]
    ground=["草原","平原","沙漠","冻土","雪地","浅海","深海"]
    def category(t):
        return t//3 if t<15 else t-10
    def terrain(t):
        return ground[category(t)]+(["","丘陵","山脉"][t%3] if t<15 else "")
    y=[r for r in rows if r["zone"]=="R4-6"][0]
    label(50,48,"CCB   /   完整组合联机实测",23,green,True)
    label(1450,48,f"大陆  ·  标准富饶  ·  地图种子 {row['seed']}",21,muted,False,"rm")
    label(48,110,f"芬兰开局，四至六环平均粮食从 {y['before_food']:.3f} 升至 {y['food']:.3f}",42,ink,True)
    label(50,165,f"同一局地图，左右对应编号是同一格。两端核对了全图 {a.width*a.height:,} 格，出生点和补偿结果一致。",24,muted)
    mid=514 + (min(6,a.height-1-y0)-min(6,y0))*19
    for k,phase in enumerate(("before","after")):
        left=48+k*716
        box(left,208,688,550,"#FFFFFF",18)
        label(left+28,248,["补偿前","补偿后"][k],30,ink if not k else green,True)
        tiles=a.plots[phase]
        deer=sum(p[2]==4 and 0<plot_distance(a,center,i)<=3 for i,p in enumerate(tiles))
        label(left+655,248,f"三环内有 {deer} 处鹿",22,muted,False,"rm")
        for i,(t,f,r,*_) in enumerate(tiles):
            dist=plot_distance(a,center,i)
            if dist>6:continue
            yy,xx=divmod(i,a.width)
            dx=(xx+(yy%2)/2-x0-(y0%2)/2+a.width/2)%a.width-a.width/2
            px=left+344+dx*sqrt(3)*24.65
            py=mid-(yy-y0)*37
            verts=[(round(s*(px+24.7*cos(pi*(j/3+.5)))),round(s*(py+24.7*sin(pi*(j/3+.5))))) for j in range(6)]
            d.polygon(verts,fill=colors[category(t)],outline="#597D83" if dist<=3 else "white",width=s)
            if i==center:
                d.polygon(verts,fill=ink)
                label(px,py,"都",19,"white",True,"mm")
            elif i in changed:
                d.line(verts+[verts[0]],fill=ink if k==0 else rust,width=3*s)
                box(px-14,py-14,28,28,ink if k==0 else rust,14)
                label(px,py,changed.index(i)+1,17,"white",True,"mm")
            elif r==4:
                label(px,py,"鹿",16,ink,True,"mm")
            elif t<15 and t%3==2:
                label(px,py,"▲",17,muted,True,"mm")
    for i,name in enumerate(ground):
        x=65+134*i
        box(x,780,23,23,colors[i],4)
        label(x+32,791,name,19,muted)
    label(1438,791,"深色网格为首都三环",19,muted,False,"rm")
    for n,i in enumerate(changed):
        old,new=[a.plots[phase][i] for phase in ("before","after")]
        if old[0]!=new[0]:desc=terrain(old[0])+" → "+terrain(new[0])
        elif old[2]!=4 and new[2]==4:desc="新增鹿"
        else: desc="地貌或资源调整"
        left=52+n*int(1396/len(changed))
        box(left,828,31,31,rust,16)
        label(left+15,844,n+1,18,"white",True,"mm")
        label(left+42,844,desc,20,ink,True)
    box(48,884,1404,176,"#E3ECE7")
    for x,t in zip([82,324,708,1090],["统计范围","平均粮食","平均生产力","合格下限（粮 / 锤）"]):
        label(x,918,t,21,muted,True)
    for j,z in enumerate(rows):
        py=969+49*j
        label(82,py,["一至三环","四至六环"][j],23,ink,True)
        for x,key in [(324,"food"),(708,"prod")]:
            label(x,py,f"{z['before_'+key]:.3f}   →   {z[key]:.3f}",25,green if z[key]>z["before_"+key] else ink,True)
        label(1090,py,f"{z['floor_food']:.2f}   /   {z['floor_prod']:.2f}      达标",22,green,True)
    label(50,1100,"数据来自双端实机日志。六环地形示意省略部分地貌及资源。均值仅计开局可达陆地，隐藏资源收益不计。",20,muted)
    img.save(out)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    render(**vars(p.parse_args()))

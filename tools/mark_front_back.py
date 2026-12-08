import bpy,sys
path=sys.argv[-1]; bpy.ops.wm.open_mainfile(filepath=path); arm=[o for o in bpy.data.objects if o.type=='ARMATURE'][0]
def mat(name,rgb):
    m=bpy.data.materials.get(name) or bpy.data.materials.new(name); m.diffuse_color=(*rgb,1.0); return m
white=mat("ORNA_mark_front",(0.97,0.97,0.97)); dark=mat("ORNA_mark_back",(0.05,0.05,0.07))
n=0
for o in [o for o in arm.children if o.type=='MESH' and o.parent_type=='BONE' and o.name!='Head']:
    me=o.data
    for m in (white,dark):
        if m.name not in [x.name for x in me.materials if x]: me.materials.append(m)
    iw=[x.name for x in me.materials].index(white.name); ib=[x.name for x in me.materials].index(dark.name)
    mw=o.matrix_world.to_3x3()
    for p in me.polygons:
        nw=(mw@p.normal).normalized()   # world normal at rest: +Y = front
        if nw.y>0.88: p.material_index=iw; n+=1
        elif nw.y<-0.88: p.material_index=ib
    me.update()
bpy.ops.wm.save_mainfile(filepath=path); print("MARKED",path,n)

"""Display-only DAE → GLB cache; original URDF/meshes and mesh detail stay intact.

Rerun's DAE path re-parses large XML arrays when an Asset3D color changes.
Assimp's C API is optional; unsupported assets keep their original display path.
"""
from pathlib import Path
from functools import lru_cache
from xml.etree import ElementTree as ET
import ctypes,ctypes.util,json,struct,threading
import numpy as np
from .core import digest
from collector.live_pose import matrix

_lock=threading.RLock()


def dae_bounds(path):
    root=ET.parse(path).getroot();ns={'c':root.tag.split('}')[0].strip('{')}
    geometry={g.get('id'):g for g in root.findall('c:library_geometries/c:geometry',ns)};points=[];triangles=0
    def walk(node,parent):
        nonlocal triangles
        local=np.eye(4)
        for child in node:
            tag=child.tag.split('}')[-1]
            if tag=='matrix':local=local@np.fromstring(child.text,sep=' ').reshape(4,4)
            elif tag in ['rotate','translate','scale']:raise ValueError('Unverified Collada node transform; keeping source')
        world=parent@local
        for instance in node.findall('c:instance_geometry',ns):
            g=geometry[instance.get('url').lstrip('#')];mesh=g.find('c:mesh',ns)
            positions=mesh.find('c:vertices/c:input[@semantic="POSITION"]',ns).get('source').lstrip('#')
            source=mesh.find(f'c:source[@id="{positions}"]/c:float_array',ns)
            values=np.fromstring(source.text,sep=' ').reshape(-1,3)
            points.append(values@world[:3,:3].T+world[:3,3])
            for t in mesh.findall('c:triangles',ns):triangles+=int(t.get('count'))
            for p in mesh.findall('c:polylist',ns):triangles+=int((np.fromstring(p.find('c:vcount',ns).text,sep=' ',dtype=int)-2).sum())
        for child in node.findall('c:node',ns):walk(child,world)
    visual_id=root.find('c:scene/c:instance_visual_scene',ns).get('url').lstrip('#')
    visual=root.find(f'c:library_visual_scenes/c:visual_scene[@id="{visual_id}"]',ns)
    for node in visual.findall('c:node',ns):walk(node,np.eye(4))
    if not points:raise ValueError('No display mesh geometry')
    all_points=np.concatenate(points)
    return np.array([all_points.min(0),all_points.max(0)]),triangles


def glb_bounds(path):
    blob=Path(path).read_bytes()
    if blob[:4]!=b'glTF':raise ValueError('Expected binary glTF')
    size,kind=struct.unpack_from('<I4s',blob,12)
    if kind!=b'JSON':raise ValueError('Expected glTF JSON')
    doc=json.loads(blob[20:20+size]);binary=memoryview(blob)[28+size:];points=[];triangles=0
    def walk(index,parent):
        nonlocal triangles
        node=doc['nodes'][index];local=np.eye(4)
        if 'matrix' in node:local=np.array(node['matrix']).reshape(4,4).T
        else:
            local[:3,:3]=matrix(node.get('rotation',[0,0,0,1]))@np.diag(node.get('scale',[1,1,1]));local[:3,3]=node.get('translation',[0,0,0])
        world=parent@local
        if 'mesh' in node:
            for primitive in doc['meshes'][node['mesh']]['primitives']:
                a=doc['accessors'][primitive['attributes']['POSITION']];view=doc['bufferViews'][a['bufferView']]
                if a['componentType']!=5126 or a['type']!='VEC3':raise ValueError('Unsupported position encoding')
                p=np.ndarray((a['count'],3),dtype='<f4',buffer=binary,offset=view.get('byteOffset',0)+a.get('byteOffset',0),strides=(view.get('byteStride',12),4))
                points.append(p@world[:3,:3].T+world[:3,3])
                if primitive.get('mode',4)!=4:raise ValueError('Non-triangle mesh')
                triangles+=doc['accessors'][primitive['indices']]['count']//3 if 'indices' in primitive else a['count']//3
        for child in node.get('children',[]):walk(child,world)
    for node in doc['scenes'][doc.get('scene',0)]['nodes']:walk(node,np.eye(4))
    if not points:raise ValueError('No converted mesh geometry')
    p=np.concatenate(points)
    return np.array([p.min(0),p.max(0)]),triangles


@lru_cache(maxsize=1)
def assimp():
    library=ctypes.util.find_library('assimp')
    if not library:raise OSError('Optional libassimp is unavailable')
    lib=ctypes.CDLL(library)
    lib.aiCreatePropertyStore.restype=ctypes.c_void_p
    lib.aiSetImportPropertyInteger.argtypes=[ctypes.c_void_p,ctypes.c_char_p,ctypes.c_int]
    lib.aiImportFileExWithProperties.argtypes=[ctypes.c_char_p,ctypes.c_uint,ctypes.c_void_p,ctypes.c_void_p];lib.aiImportFileExWithProperties.restype=ctypes.c_void_p
    lib.aiExportScene.argtypes=[ctypes.c_void_p,ctypes.c_char_p,ctypes.c_char_p,ctypes.c_uint];lib.aiExportScene.restype=ctypes.c_int
    lib.aiReleaseImport.argtypes=[ctypes.c_void_p];lib.aiReleasePropertyStore.argtypes=[ctypes.c_void_p]
    return lib


def convert(source,target):
    lib=assimp();props=lib.aiCreatePropertyStore();scene=None
    try:
        # Preserve the node coordinates used by the original Rerun/URDF DAE path.
        # Assimp otherwise adds a Z_UP→Y_UP root rotation, changing the robot.
        lib.aiSetImportPropertyInteger(props,b'IMPORT_COLLADA_IGNORE_UP_DIRECTION',1)
        scene=lib.aiImportFileExWithProperties(str(source).encode(),8,None,props)
        if not scene:raise ValueError('Assimp could not read the source mesh')
        if lib.aiExportScene(scene,b'glb2',str(target).encode(),0)!=0:raise ValueError('Assimp could not export binary glTF')
    finally:
        if scene:lib.aiReleaseImport(scene)
        lib.aiReleasePropertyStore(props)


@lru_cache(maxsize=8)
def display_urdf(urdf,signature,cache_root):
    source=Path(urdf);root=Path(cache_root)/'display-assets-v1';root.mkdir(parents=True,exist_ok=True)
    tree=ET.parse(source);meshes=tree.findall('.//mesh');report={'original_urdf':str(source),'converted':[],'kept_source':[]}
    with _lock:
        for mesh in meshes:
            original=Path(mesh.get('filename',''))
            if original.suffix.lower()!='.dae' or not original.is_absolute():continue
            sha=digest(original);target=root/(sha+'.glb');meta=target.with_suffix('.json')
            try:
                if not target.is_file() or not meta.is_file():
                    tmp=target.with_suffix('.building.glb');convert(original,tmp)
                    before,n_before=dae_bounds(original);after,n_after=glb_bounds(tmp)
                    if n_before!=n_after or not np.allclose(before,after,atol=1e-5,rtol=1e-5):
                        tmp.unlink(missing_ok=True);raise ValueError('Converted geometry does not match source bounds/triangle count')
                    tmp.replace(target);meta.write_text(json.dumps({'source':str(original),'source_sha256':sha,'triangles':n_before,'source_bounds':before.tolist(),'converted_bounds':after.tolist(),'max_bounds_delta_m':float(np.max(np.abs(before-after)))},indent=2))
                mesh.set('filename',str(target));report['converted'].append(str(original))
            except (ValueError,OSError,AttributeError,KeyError) as exc:report['kept_source'].append({'source':str(original),'reason':str(exc)})
        if not report['converted']:return str(source),report
        output=root/(signature+'.urdf');tree.write(output,encoding='utf-8',xml_declaration=True)
        output.with_suffix('.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
        return str(output),report

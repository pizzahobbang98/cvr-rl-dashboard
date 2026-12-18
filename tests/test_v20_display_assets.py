import ctypes.util
from pathlib import Path
from xml.etree import ElementTree as ET
import numpy as np
import pytest
from backend.core import digest
from backend.display_assets import convert,dae_bounds,glb_bounds,display_urdf


@pytest.mark.skipif(not ctypes.util.find_library('assimp'),reason='Optional Assimp is unavailable')
def test_display_conversion_preserves_node_coordinates_and_triangle_detail(tmp_path):
    dae=tmp_path/'mesh.dae'
    dae.write_text('''<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1"><asset><unit name="meter" meter="1"/><up_axis>Z_UP</up_axis></asset><library_geometries><geometry id="g"><mesh><source id="positions"><float_array id="a" count="9">0 0 0 1 0 0 0 1 0</float_array><technique_common><accessor source="#a" count="3" stride="3"><param name="X" type="float"/><param name="Y" type="float"/><param name="Z" type="float"/></accessor></technique_common></source><vertices id="v"><input semantic="POSITION" source="#positions"/></vertices><triangles count="1"><input semantic="VERTEX" source="#v" offset="0"/><p>0 1 2</p></triangles></mesh></geometry></library_geometries><library_visual_scenes><visual_scene id="scene"><node id="part"><matrix>1 0 0 .3 0 0 -1 .4 0 1 0 .5 0 0 0 1</matrix><instance_geometry url="#g"/></node></visual_scene></library_visual_scenes><scene><instance_visual_scene url="#scene"/></scene></COLLADA>''')
    before=digest(dae);glb=tmp_path/'mesh.glb';convert(dae,glb)
    original,n=dae_bounds(dae);converted,m=glb_bounds(glb)
    assert n==m==1
    assert original==pytest.approx(np.array([[.3,.4,.5],[1.3,.4,1.5]]))
    assert converted==pytest.approx(original,abs=1e-6)
    assert digest(dae)==before
    urdf=tmp_path/'robot.urdf';urdf.write_text(f'<robot name="r"><link name="body"><visual><geometry><mesh filename="{dae}"/></geometry></visual></link></robot>')
    sha=digest(urdf);cached,report=display_urdf(str(urdf),'test-model',str(tmp_path/'cache'))
    assert cached!=str(urdf) and report['converted']==[str(dae)] and not report['kept_source']
    assert ET.parse(cached).find('.//mesh').get('filename').endswith('.glb')
    assert digest(urdf)==sha and digest(dae)==before


def test_invalid_optional_conversion_keeps_the_original_asset(tmp_path):
    dae=tmp_path/'invalid.dae';dae.write_text('Not a model')
    urdf=tmp_path/'robot.urdf';urdf.write_text(f'<robot name="r"><link name="body"><visual><geometry><mesh filename="{dae}"/></geometry></visual></link></robot>')
    path,report=display_urdf(str(urdf),'invalid-model',str(tmp_path/'cache'))
    assert path==str(urdf) and report['kept_source'] and not report['converted']

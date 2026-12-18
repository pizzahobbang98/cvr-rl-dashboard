from backend.robot import robot_selection_patch,selection_parts
from backend.rerun_compat import RrdReader
from test_v4_analysis import fixture_session
from backend.sessions import import_session
import pytest
from pathlib import Path


def test_fixed_accessory_visuals_select_the_joint_that_moves_them(tmp_path):
    store,run=fixture_session(tmp_path)
    urdf=Path(run['session_root'])/'robot.urdf'
    shape='<geometry><sphere radius=".02"/></geometry>'
    accessory=f'<link name="rod"><visual>{shape}</visual><collision>{shape}</collision></link>'
    mount='<link name="mount"/><joint name="mount_joint" type="fixed"><parent link="arm"/><child link="mount"/></joint>'
    rod='<joint name="rod_joint" type="fixed"><parent link="mount"/><child link="rod"/></joint>'
    urdf.write_text(urdf.read_text().replace('</robot>',accessory+mount+rod+'</robot>'))
    run=import_session(store,urdf.parent)
    parts={p['name']:p for p in selection_parts(run)}
    assert any('/visual_geometries/rod/' in p for p in parts['hinge']['entity_paths'])
    assert any('/collision_geometries/' in p and '/rod/' in p for p in parts['hinge']['entity_paths'])
    assert not any('/rod/' in p for p in parts['__body__']['entity_paths'])
    assert len(run['robot']['joints'][0]['entity_paths'])==1


def patch_chunks(tmp_path,data,index):
    path=tmp_path/f'patch-{index}.rrd';path.write_bytes(data)
    return list(RrdReader(path).stream().to_chunks())


def test_incremental_color_patch_contains_only_previous_and_selected_geometry(tmp_path):
    store,run=fixture_session(tmp_path)
    # Add an actual unrelated root visual; it must not be reparsed on arm clicks.
    root=__import__('pathlib').Path(run['session_root']);urdf=root/'robot.urdf'
    urdf.write_text(urdf.read_text().replace('<link name="base"/>','<link name="base"><visual><geometry><box size=".3 .3 .1"/></geometry></visual></link>'))
    run=import_session(store,root);joint=run['robot']['joints'][0]
    full=patch_chunks(tmp_path,robot_selection_patch(store,run['id'],'0','0','hinge'),9)
    assert len({c.entity_path for c in full})==2
    data=robot_selection_patch(store,run['id'],'0','0','hinge',incremental=True)
    chunks=patch_chunks(tmp_path,data,0)
    assert chunks and {c.entity_path for c in chunks}==set(joint['entity_paths'])
    for chunk in chunks:
        assert all('blob' not in n and 'positions' not in n and 'translation' not in n for n in chunk.to_record_batch().schema.names)
    # Clearing a selection restores its original color, without updating other geometry.
    clear=patch_chunks(tmp_path,robot_selection_patch(store,run['id'],'0','0',None,previous_joint='hinge',incremental=True),1)
    assert {c.entity_path for c in clear}==set(joint['entity_paths'])
    assert clear[0].to_record_batch().to_pydict()!=chunks[0].to_record_batch().to_pydict()
    with pytest.raises(ValueError,match='이전에'):robot_selection_patch(store,run['id'],'0','0','hinge',previous_joint='missing',incremental=True)

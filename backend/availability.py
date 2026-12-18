"""Distinguish absent channels, empty recorded columns and per-sample gaps."""
import pyarrow as pa
import pyarrow.compute as pc


def signal_availability(table, specs):
    channels=[]
    for spec in specs:
        name=spec['name']
        if name not in table.column_names:continue
        column=table[name]
        count=0 if pa.types.is_null(column.type) else pc.count(column).as_py() if pa.types.is_boolean(column.type) else pc.sum(pc.fill_null(pc.is_finite(column),False)).as_py() or 0
        derived=spec.get('provenance')=='derived'
        channels.append({'name':name,'valid_count':int(count),'missing_count':table.num_rows-int(count),
                         'kind':'derived' if derived else 'recorded','status':'available' if count else 'empty'})
    return {'rows':table.num_rows,'channels':channels,
            'recorded':sum(c['status']=='available' and c['kind']=='recorded' for c in channels),
            'derived':sum(c['status']=='available' and c['kind']=='derived' for c in channels),
            'empty':sum(c['status']=='empty' for c in channels),
            'basis':'finite_original_samples_in_selected_episode'}

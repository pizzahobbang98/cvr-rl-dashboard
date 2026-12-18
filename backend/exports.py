import io
import threading

_lock=threading.Lock()


def plot_signals(raw,names,run,format):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import numpy as np
    with _lock,plt.rc_context({'svg.fonttype':'none','font.family':'DejaVu Sans','axes.spines.top':False,'axes.spines.right':False,'font.size':10}):
        fig,axes=plt.subplots(len(names),1,figsize=(10,max(3,len(names)*2.1)),sharex=True,squeeze=False,layout='constrained')
        for index,name in enumerate(names):
            axis=axes[index,0]
            y=np.array([v if v is not None else np.nan for v in raw[name]])
            axis.plot(raw['_step'],y,color=['#006d77','#225db4','#9c4c0b'][index%3],linewidth=1.2)
            unit=next((s.get('unit','') for s in run.get('signals',[]) if s['name']==name),'')
            axis.set_ylabel(name+(f' [{unit}]' if unit else ''),fontsize=8);axis.grid(alpha=.18)
        axes[-1,0].set_xlabel({'update':'Learner update','elapsed_seconds':'Elapsed seconds'}.get(run['axis'],'Episode step'))
        fig.suptitle(f'{run["name"]} | original recorded values',fontsize=11)
        output=io.BytesIO();fig.savefig(output,format=format,dpi=180);plt.close(fig)
        return output.getvalue()


def plot_evaluations(records,metric,format):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from pathlib import Path
    with _lock,plt.rc_context({'svg.fonttype':'none','font.family':'DejaVu Sans','axes.spines.top':False,'axes.spines.right':False}):
        fig,axis=plt.subplots(figsize=(8,4.5),layout='constrained')
        axis.bar([f'seed {r["seed"]}' for r in records],[r['metrics'][metric] for r in records],color='#087983',width=.55)
        axis.set_ylabel(metric);axis.set_xlabel('Evaluation seed (not independent training runs)')
        axis.set_title(Path(str(records[0]['protocol'].get('checkpoint','checkpoint'))).name+' | '+metric,fontsize=11)
        axis.grid(axis='y',alpha=.2);axis.set_axisbelow(True)
        output=io.BytesIO();fig.savefig(output,format=format,dpi=180);plt.close(fig)
        return output.getvalue()

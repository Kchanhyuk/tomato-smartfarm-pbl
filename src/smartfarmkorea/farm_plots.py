"""개별 시계열/분포 그림은 반드시 Git 제외 분석 디렉터리에만 저장한다."""
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

from ..plots import configure_plotting
from .audit import numeric_view

LABELS={
 '내부-내부온도':'Inside temperature', '내부-내부습도':'Inside humidity', '내부-내부CO2':'Inside CO2',
 '내부-누적일사량(가공_내부)':'Inside cumulative radiation', '외부-누적일사량(가공_외부)':'Outside cumulative radiation',
 '내부-내부일사량':'Inside irradiance','외부-외부일사량':'Outside irradiance','외부-외부온도':'Outside temperature',
 '내부-이슬점온도':'Inside dew point','내부-절대습도':'Absolute humidity',
 '토양-토양EC':'Soil EC','토양-토양PH':'Soil pH','토양-지중온도':'Root-zone temperature','토양-지습':'Soil moisture',
 '토양-수분함량':'Moisture content (unit unknown)','양액-배지무게':'Substrate weight','양액-배지온도':'Substrate temperature',
 '양액-(양액)공급량':'Supply reading (unit unknown)','양액-(양액)배액량':'Drainage reading (unit unknown)',
 '양액-(양액)공급EC':'Supply EC','양액-(양액)배액EC':'Drainage EC',
 '양액-(양액)공급PH':'Supply pH','양액-(양액)배액PH':'Drainage pH','양액-양액수온':'Solution temperature',
 '외부-강우감지':'Rain detection','외부-외부풍향':'Wind direction','외부-외부풍속':'Wind speed',
 'growth_length':'Growth length (cm)','stem_diameter':'Stem diameter (mm)','inflorescence_height':'Inflorescence height (cm)'}
KEY=['내부-내부온도','내부-내부습도','내부-내부CO2']


def label(name):
    if name.startswith('feature__'):
        name=name[len('feature__'):].removesuffix('__mean')
    return LABELS.get(name,name)


def finish(fig,path,title):
    fig.suptitle(title,fontsize=13)
    fig.text(.01,.01,'Source exports; missing values remain gaps. Export units/aggregation are not fully confirmed. Research only.',fontsize=8,color='#52645B')
    fig.tight_layout(rect=(0,.035,1,.95))
    fig.savefig(path,dpi=150)
    plt.close(fig)


def dates(axis):
    locator=mdates.AutoDateLocator(minticks=4,maxticks=7)
    axis.xaxis.set_major_locator(locator)
    axis.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    axis.grid(alpha=.2)


def growth_view(bundle):
    g=bundle['growth']
    return pd.DataFrame({'week':pd.to_numeric(g['주차']),
        'date':pd.to_datetime(g['조사일']),
        'growth_length':numeric_view(g['생장길이(mm)'])[0]/10,
        'stem_diameter':numeric_view(g['줄기직경(mm)'])[0],
        'inflorescence_height':numeric_view(g['화방높이(mm)'])[0]/10})


def plot_farm(bundle, folder, correlation=None):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    if 'smartfarmkorea_private' not in folder.resolve().parts:
        raise ValueError('개별 농가 그림은 Git 제외 경로에 저장하세요.')
    configure_plotting()
    plt.rcParams.update({'axes.spines.top':False,'axes.spines.right':False,'font.size':9})
    h,d,w=(bundle['frames'][s] for s in ('hourly','daily','weekly'))
    paths=[];fid=bundle['farm_id']
    for scale,frame in [('hourly',h),('daily',d),('weekly',w)]:
        fig,axes=plt.subplots(3,1,figsize=(11,8),sharex=True)
        for axis,field in zip(axes,KEY):
            if field not in frame:
                axis.text(.5,.5,'Variable not collected',transform=axis.transAxes,ha='center');continue
            v=frame[field]
            if scale!='weekly':
                grid=pd.date_range(v.index.min(),v.index.max(),freq='h' if scale=='hourly' else 'D')
                v=v.reindex(grid)
            axis.plot(v.index,v.values,color='#1D6B45',linewidth=.75 if scale=='hourly' else 1.1,label='Provided export')
            if scale=='daily' and field in h:
                recon=h[field].groupby(h.index.normalize()).mean().reindex(v.index)
                axis.plot(recon.index,recon.values,color='#286FB4',alpha=.55,linewidth=.8,label='Equal-hour mean candidate')
            axis.set_ylabel(label(field));axis.grid(alpha=.2)
            if scale!='weekly':dates(axis)
        if scale=='daily':axes[0].legend(loc='upper right',fontsize=8)
        axes[-1].set_xlabel('Recorded week label (definition unconfirmed)' if scale=='weekly' else 'Source local clock (research KST assumption)')
        path=folder/f'{scale}_environment.png';finish(fig,path,f'{fid} | {scale} environmental records');paths.append(path)
    gv=growth_view(bundle)
    fig,axes=plt.subplots(3,1,figsize=(11,7),sharex=True)
    for axis,field in zip(axes,['growth_length','stem_diameter','inflorescence_height']):
        axis.plot(gv.week,gv[field],marker='o',markersize=3,color='#1D6B45',linewidth=1)
        axis.set_ylabel(LABELS[field]);axis.grid(alpha=.2)
    axes[-1].set_xlabel('Recorded survey week (not an inferred calendar week)')
    path=folder/'growth_by_survey_week.png';finish(fig,path,f'{fid} | Growth surveys; original zeros/outliers retained');paths.append(path)
    grid=pd.date_range(h.index.min().normalize(),h.index.max().normalize()+pd.Timedelta(hours=23),freq='h')
    missing=h.reindex(grid).isna().groupby(grid.to_period('M')).mean().T
    fig,axis=plt.subplots(figsize=(11,max(5,len(missing)*.27)))
    im=axis.imshow(missing.values,aspect='auto',vmin=0,vmax=1,cmap='YlOrRd')
    axis.set_yticks(range(len(missing)),[label(c) for c in missing.index],fontsize=8)
    axis.set_xticks(range(len(missing.columns)),[str(c) for c in missing.columns],rotation=45,ha='right')
    fig.colorbar(im,ax=axis,label='Missing fraction vs complete hourly clock grid')
    path=folder/'monthly_missingness.png';finish(fig,path,f'{fid} | Missingness within exported date span (edge months are partial)');paths.append(path)
    fig,axes=plt.subplots(2,3,figsize=(12,7))
    hist=[(h[c],label(c)) for c in KEY if c in h]+[(gv[c],LABELS[c]) for c in ['growth_length','stem_diameter','inflorescence_height']]
    for axis,(v,title) in zip(axes.flat,hist):
        axis.hist(v.dropna(),bins=25,color='#2D7851',alpha=.8);axis.set_title(title);axis.set_ylabel('Record count')
    path=folder/'variable_distributions.png';finish(fig,path,f'{fid} | Descriptive distributions; observations are dependent');paths.append(path)
    supply=[c for c in h if '공급' in c or '배액' in c]
    if supply:
        fig,axes=plt.subplots(len(supply),1,figsize=(11,2.3*len(supply)),sharex=True,squeeze=False)
        for axis,field in zip(axes.flat,supply):
            v=h[field].reindex(grid);axis.plot(v.index,v.values,color='#286FB4',linewidth=.8)
            axis.set_ylabel(label(field));dates(axis)
        path=folder/'supply_drainage_records.png';finish(fig,path,f'{fid} | Supply/drainage readings; zeros and units unconfirmed');paths.append(path)
    if correlation is not None and len(correlation):
        fig,axis=plt.subplots(figsize=(11,9))
        palette=plt.get_cmap('RdBu_r').copy();palette.set_bad('#D6D6D6')
        im=axis.imshow(np.ma.masked_invalid(correlation.values),vmin=-1,vmax=1,cmap=palette)
        names=[label(c) for c in correlation.index]
        axis.set_xticks(range(len(names)),names,rotation=60,ha='right',fontsize=8)
        axis.set_yticks(range(len(names)),names,fontsize=8)
        fig.colorbar(im,ax=axis,label='Spearman r (at least 8 paired surveys)')
        from matplotlib.patches import Patch
        axis.legend(handles=[Patch(facecolor='#D6D6D6',label='Not estimable: missing / constant / fewer than 8 pairs')],
                    loc='upper left',bbox_to_anchor=(0,1.085),fontsize=8,frameon=False)
        path=folder/'environment_growth_correlation.png';finish(fig,path,f'{fid} | Within-farm exploratory association; no causal/yield claim');paths.append(path)
    return [str(p) for p in paths]


def plot_cohort(bundles,folder):
    folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
    plastic={fid:b for fid,b in bundles.items() if b['facility']=='plastic'}
    fig,axes=plt.subplots(2,3,figsize=(13,8))
    for axis,field in zip(axes.flat,KEY+['growth_length','stem_diameter','inflorescence_height']):
        values=[];names=[]
        for fid,b in plastic.items():
            series=b['frames']['hourly'][field] if field in KEY else growth_view(b)[field]
            if series.notna().any():values.append(series.dropna().to_numpy());names.append(fid+'\nn='+str(series.notna().sum()))
        axis.boxplot(values,showfliers=True,flierprops={'markersize':2})
        axis.set_xticks(range(1,len(names)+1),names)
        axis.set_title(label(field));axis.grid(axis='y',alpha=.2);axis.tick_params(axis='x',labelsize=8)
    path=folder/'plastic_farm_descriptive_comparison.png'
    finish(fig,path,'Eight plastic greenhouses | n = dependent records; periods/sensors differ; no ranking')
    return [str(path)]

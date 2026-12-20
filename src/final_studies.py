"""최종 보고서 재현. 운영 추론/진단과 분리하며 원자료를 수정하지 않는다."""
from pathlib import Path
import numpy as np
import pandas as pd
from .yield_research import FEATURES,load_yield_bundle,runtime_status
from .artifacts.runtime import load_internal_model

GROWTH=('growth_length','stem_diameter','inflorescence_height')

def growth_type(values,top):
    """최종 보고서 코드5의 순서. 표본 SD(ddof=1), 결측/0 SD는 보류."""
    means=top[list(GROWTH)].mean();sd=top[list(GROWTH)].std(ddof=1)
    x=pd.Series(values).reindex(GROWTH)
    if x.isna().any() or not np.isfinite(x.astype(float)).all() or sd.isna().any() or not np.isfinite(sd).all() or (sd<=0).any():
        return '판정 보류',{}
    z=(x-means)/sd
    if z.growth_length>1.5 and z.stem_diameter< -1.5:label='부진 (웃자람)'
    elif z.stem_diameter< -1.5 or z.inflorescence_height< -1.5:label='부진 (세력 약화)'
    elif z.stem_diameter>1.5 and z.inflorescence_height>1.5:label='주의 (과번무)'
    elif z.growth_length< -1.5:label='관찰 (생장 정체)'
    else:label='정상 (연구 규칙)'
    return label,z.to_dict()

def top_references(frame,stage):
    f=frame[frame.stage_id.eq(stage)]
    keys=['solar_radiation_lower','solar_radiation_upper','outside_temperature_lower','outside_temperature_upper']
    return f[f['yield'].eq(f.groupby(keys)['yield'].transform('max'))]

def weekly_replay(root,source,*,confirmed=False,correct_units=True):
    """실제 농가 운영 경로가 아닌 명시적인 보고서 재현 전용. 원 수치/교정 출력을 분리."""
    if confirmed is not True:raise ValueError('단위·기간 미확인인 연구 재현 가정에 동의해야 합니다.')
    bundle=load_yield_bundle(root)
    ok,message=runtime_status(bundle)
    if not bundle.ready or not ok:raise ValueError(message)
    d=source.copy();cols={'양액-(양액)공급량':'irrigation_daily','줄기직경(mm)':'stem_diameter','화방높이(mm)':'inflorescence_height'}
    if not set(cols).issubset(d):raise ValueError('필수 열: '+', '.join(cols))
    x=d[list(cols)].rename(columns=cols).apply(pd.to_numeric,errors='coerce')
    x.loc[x.inflorescence_height.eq(0),'inflorescence_height']=np.nan
    if correct_units:x['inflorescence_height']/=10
    valid=x.notna().all(axis=1)&np.isfinite(x).all(axis=1)&x.ge(0).all(axis=1)
    result=pd.DataFrame(index=d.index)
    for c in ['조사일','주차']:
        if c in d:result[c]=d[c]
    result=pd.concat([result,x],axis=1);result['원 모델 출력']=np.nan
    model=load_internal_model(root,'yield_prediction',allow_research=True)
    if valid.any():result.loc[valid,'원 모델 출력']=model.predict(x.loc[valid,list(FEATURES)])
    result['보고서 방식 0절단 출력']=result['원 모델 출력'].clip(lower=0)
    result['상태']=np.where(valid,'연구 재현 가능','필수값 누락·오류/화방높이 0')
    result['단위 처리']='화방높이 mm→cm' if correct_units else '원 코드 숫자 척도 (단위 오류 포함)'
    result['학습 범위']=False
    if valid.any():
        inside=pd.Series(True,index=x.index)
        for c in FEATURES:inside &= x[c].between(bundle.training[c].min(),bundle.training[c].max())
        result['학습 범위']=inside&valid
    result['해석 제한']='급액량 기준·생산량 기간 미확인; 주별/총생산량 kg로 확정 불가. 학습 조합 외삽 포함 가능.'
    return result

def prepare_hourly(source,*,bridge=False):
    aliases={'timestamp':'time','수집일':'time','온도':'temperature','내부-내부온도':'temperature','습도':'humidity','내부-내부습도':'humidity','내부-이슬점온도':'dewpoint','이슬점':'dewpoint'}
    d=source.rename(columns=aliases).copy()
    if not {'time','temperature','humidity'}.issubset(d):raise ValueError('수집일, 내부-내부온도, 내부-내부습도 열이 필요합니다.')
    if d.columns.duplicated().any():raise ValueError('동일 변수에 중복 센서/별칭이 있습니다. 센서를 먼저 선택하세요.')
    s=d.time.astype(str).str.strip()
    t=pd.to_datetime(s,format='%Y-%m-%d %H%M%S',errors='coerce')
    t=t.fillna(pd.to_datetime(s,format='mixed',errors='coerce'))
    if t.isna().any():raise ValueError('해석 불가 시각이 있습니다. 원본 시각 형식을 확인하세요.')
    d.index=pd.DatetimeIndex(t);d=d.drop(columns='time').sort_index()
    if d.index.duplicated().any():raise ValueError('동일 시각 중복/복수 센서는 자동 평균하지 않습니다.')
    for c in d:d[c]=pd.to_numeric(d[c],errors='coerce')
    h=d.resample('h').mean();h['observed']=d.temperature.resample('h').count().gt(0)
    h.loc[~h.temperature.between(-50,70),'temperature']=np.nan
    h.loc[~h.humidity.between(0,100),'humidity']=np.nan
    if bridge:
        for c in ['temperature','humidity']:
            missing=h[c].isna();sizes=missing.groupby((~missing).cumsum()).transform('sum')
            h[c]=h[c].where(~missing|(sizes>3),h[c].interpolate(limit_area='inside'))
    day=h.index.normalize();odd=pd.Series(False,index=h.index)
    if 'dewpoint' in h:
        odd=h.dewpoint.gt(h.temperature+1.5);odd |= odd.groupby(day).transform('sum').ge(6)
        h.loc[odd,['temperature','humidity']]=np.nan
    g=h.groupby(day)[['temperature','humidity']].agg(['min','max','count'])
    stuck=((g.temperature['max']-g.temperature['min']>=8)&(g.humidity['max']-g.humidity['min']<=5)&g.humidity['count'].ge(20)).astype(int).rolling(15,center=True,min_periods=1).sum().ge(5)
    off=pd.Series(day.map(stuck),index=h.index).fillna(False).astype(bool)
    h.loc[off,'humidity']=np.nan
    h['day']=(h.index.hour>=7)&(h.index.hour<18)
    for c in ['내부-내부일사량','외부-외부일사량']:
        if c in h:
            sun=h[c];m=sun.groupby(sun.index.to_period('M'));alive=m.transform('max').gt(10)&m.transform('min').le(10)
            h['day']=(sun>10).where(sun.notna()&alive,h.day).astype(bool)
    # Actual missing timestamps always break episodes, even in interpolation sensitivity mode.
    h.loc[~h.observed,['temperature','humidity']]=np.nan
    return h,dict(hours=len(h),valid=int(h[['temperature','humidity']].notna().all(axis=1).sum()),dewpoint_rejected=int(odd.sum()),humidity_rejected=int(off.sum()))

def risk_events(h,*,original_day_bug=False):
    wet=lambda a,b:h.temperature.between(a,b)&h.humidity.ge(90)
    rules={'잎곰팡이병':(wet(10,25),9),'점무늬병':(wet(20,30),9),'잿빛곰팡이병':(wet(15,24),5),'잎마름역병':(wet(10,20),10),'낮 고온':(h.temperature.gt(30)&(True if original_day_bug else h.day),3),'밤 고온':(~h.day&h.temperature.gt(20),6),'저온 장해':(h.temperature.lt(10),4)}
    rows=[]
    for name,(hit,need) in rules.items():
        hit=hit.fillna(False);groups=(~hit|h.index.to_series().diff().ne(pd.Timedelta(hours=1))).cumsum()
        for _,g in h[hit].groupby(groups[hit]):
            if len(g)>=need:rows.append(dict(유형=name,시작=g.index[0],끝=g.index[-1]+pd.Timedelta(hours=1),지속시간=len(g),기준시간=need))
    return pd.DataFrame(rows,columns=['유형','시작','끝','지속시간','기준시간'])

def recent_risks(events,end):
    end=pd.Timestamp(end);start=end-pd.Timedelta(days=7);rows=[]
    for name,g in events[(events['끝']>start)&(events['시작']<end)].groupby('유형'):
        durations=[(min(b,end)-max(a,start)).total_seconds()/3600 for a,b in zip(g['시작'],g['끝'])]
        rows.append(dict(유형=name,횟수=len(g),최대지속시간=max(durations),등급='연구 위험' if len(g)>=3 or sum(durations)>=3*g['기준시간'].iloc[0] else '연구 주의'))
    return pd.DataFrame(rows)

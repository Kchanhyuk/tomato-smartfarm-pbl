"""비교 결과의 시각화 어댑터. 선정·결측·원 단위 차이 계산은 변경하지 않는다."""
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from .benchmark import METRICS

GROUPS = {'온실 환경': METRICS[4:10], '생육 상태': METRICS[1:4],
          '급액 관리': METRICS[10:], '생산량': ['yield']}
VALID = ('comparable', 'comparable_no_scale')


def group_rows(comparison, group='전체'):
    if group == '전체':
        return comparison.copy()
    return comparison[comparison.variable.isin(GROUPS[group])].copy()


def radar_data(frame, stage_id, comparison):
    """시기 중앙값/IQR 척도에 공통 양의 이동량을 더한다. 잘라내기 없음."""
    eligible = comparison[comparison.variable.ne('yield') & comparison.status.eq('comparable')
                          & comparison.stage_iqr.gt(0)].copy()
    output = []
    stage = frame[frame.stage_id.eq(stage_id)]
    for _, row in eligible.iterrows():
        median = stage[row.variable].median()
        values = np.array([row.current, row.reference, median, row.stage_iqr], dtype=float)
        if not np.isfinite(values).all():
            continue
        z_current = (row.current-median)/row.stage_iqr
        z_reference = (row.reference-median)/row.stage_iqr
        if not np.isfinite([z_current,z_reference]).all():
            continue
        output.append(dict(variable=row.variable,label=row.label,current=row.current,reference=row.reference,
                           unit=row.unit,median=median,iqr=row.stage_iqr,z_current=z_current,z_reference=z_reference))
    data = pd.DataFrame(output)
    if len(data)<3:
        return data, None, '비교 가능하고 IQR이 양수인 환경·생육·급액 항목이 3개 이상일 때 표시합니다.'
    minimum = min(0.0, data.z_current.min(), data.z_reference.min())
    offset = 1.0-minimum
    data['radius_current'] = data.z_current+offset
    data['radius_reference'] = data.z_reference+offset
    return data, offset, ''


def radar_figure(data, offset):
    if offset is None or len(data)<3:
        return None
    fig=go.Figure()
    for field,name,color in [('current','현재 농가','#2563EB'),('reference','우수농가 참고 기준','#16A34A')]:
        closed=pd.concat([data,data.iloc[[0]]],ignore_index=True)
        custom=closed[['current','reference','unit']].to_numpy()
        fig.add_trace(go.Scatterpolar(r=closed[f'radius_{field}'],theta=closed.label,
            mode='lines+markers',name=name,
            fill='toself',fillcolor='rgba(37,99,235,0.10)' if field=='current' else 'rgba(22,163,74,0.10)',
            line=dict(color=color,width=2.5,dash='solid' if field=='current' else 'dash'),
            marker=dict(color=color,size=8 if field=='current' else 6,
                        symbol='circle' if field=='current' else 'diamond',line=dict(color='white',width=1)),
            customdata=custom,
            hovertemplate='%{theta}<br>현재값 %{customdata[0]} %{customdata[2]}<br>기준값 %{customdata[1]} %{customdata[2]}<extra>%{fullData.name}</extra>'))
    max_radius=float(data[['radius_current','radius_reference']].to_numpy().max())
    fig.update_layout(height=530,margin=dict(l=85,r=85,t=55,b=90),
        legend=dict(orientation='h',y=-.18),polar=dict(radialaxis=dict(range=[0,max_radius*1.08])))
    return fig


def raw_figures(comparison, group):
    """같은 단위끼리만 묶고 비교 가능 상태만 원 단위 그래프로 반환."""
    part=group_rows(comparison,group)
    part=part[part.status.isin(VALID) & part.current.notna() & part.reference.notna()]
    figures=[]
    # 횟수/길이 등은 같은 측정 단위에서만 축을 공유한다. 생산량은 독립 그룹이다.
    for unit,rows in part.groupby('unit',sort=False):
        fig=go.Figure()
        difference_units=['%p' if k=='day_humidity' else unit for k in rows.variable]
        custom=list(zip(rows.difference,difference_units))
        for field,name,color in [('current','현재 농가','#2563EB'),('reference','우수농가 참고 기준','#16A34A')]:
            fig.add_trace(go.Bar(x=rows[field],y=rows.label,orientation='h',name=name,
                marker_color=color,text=rows[field].map(lambda x:f'{x:g}'),textposition='auto',customdata=custom,
                hovertemplate='%{y}<br>%{x} '+unit+'<br>차이 %{customdata[0]} %{customdata[1]}<extra>%{fullData.name}</extra>'))
        single=len(rows)==1
        fig.update_layout(barmode='group',height=210 if single else max(250,110*len(rows)),
                          margin=dict(l=10,r=20,t=35,b=40 if single else 60),
                          xaxis_title=unit,yaxis=dict(automargin=True,tickmode='array',tickvals=list(rows.label),ticktext=list(rows.label)),
                          legend=dict(orientation='h',y=1.2 if single else -.25))
        figures.append((unit,fig))
    return figures


def readable_table(table):
    """원 수치는 그대로 보존하고 결측 표시만 바꾼 Styler를 반환한다."""
    return table.style.format(na_rep='—')

"""기존 학습 가중치를 바꾸지 않는 보완 검토 메타데이터. 이전 산출물은 먼저 보관한다."""
from datetime import datetime,timezone
import json
from pathlib import Path
import shutil

from .build import write_json
from .runtime import file_hash,verified_file


def append_review_metadata(root,summary):
    root=Path(root).resolve()
    base=root/'models'
    manifest=base/'artifact_manifest.json'
    active=json.loads(manifest.read_text(encoding='utf-8'))
    revision='new_team_data_v1'
    history=base/'history/0.1.0-research_before_new_team_data_v1'
    if not history.exists():
        history.mkdir(parents=True)
        archived={}
        # 카탈로그에 등록한 기존 산출물만 보관한다. 새 개별 농가 출력은 복사하지 않는다.
        for item in active['files']:
            src=verified_file(root,item['path'])
            dst=history/item['path']
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(src,dst)
            archived[item['path']]=file_hash(dst)
        shutil.copyfile(manifest,history/'artifact_manifest.json')
        archived['artifact_manifest.json']=file_hash(history/'artifact_manifest.json')
        write_json(history/'archive_hashes.json',archived)
    archived=json.loads((history/'archive_hashes.json').read_text(encoding='utf-8'))
    assert all(file_hash(history/path)==digest for path,digest in archived.items())
    weight_before={p.relative_to(base).as_posix():file_hash(p) for p in base.rglob('*.joblib') if 'history' not in p.parts}
    review_path=base/'reviews/new_team_data_v1.json'
    context=dict(review_version=revision,model_version='0.1.0-research',model_weights_rebuilt=False,
                 service_use_allowed=False,report='reports/new_team_data_validation.md',
                 source_files=summary['inventory'],notebook_versions={k:summary['notebook_versions'][k] for k in ('previous','incoming','corrected_review_version')},
                 review_code_files=summary['review_code_files'],
                 unit_policy=dict(growth_length='mm→cm, 원 열에서 새 열 생성',inflorescence_height='mm→cm',stem_diameter='mm 유지',
                                  supply='단위·대상 미확인. 자동 매핑/환산 금지'),
                 quality_overview={k:summary['quality'][k] for k in ('rows','columns','dated_rows','undated_rows','author_rule_candidate_rows','candidate_supply_zero_rows','farm_prediction_metrics_computed')},
                 replay=summary['replay'],research_assumptions='개별 농가 수치/예측 행은 저장하지 않음. 합계 비교도 단위 미확인 조건부 연구 수치',
                 operational_blockers=['생산량 기간/면적 집계','급액량 단위/측정 대상','시설/작물/측정 정의','현장 라벨/중심화 방식 협의'],
                 knowledge_documents=dict(official_rda_publications=False,team_compilation_and_cases=True,
                                          rules_implemented=False,rag_or_chatbot=False))
    write_json(review_path,context)
    for path in [base/'environmental_factors/metadata.json',base/'yield_prediction/metadata.json',
                 base/'growth_diagnosis/metadata.json',base/'growth_diagnosis/original_condition_centering/metadata.json',
                 base/'growth_diagnosis/fixed_stage_centering/metadata.json']:
        meta=json.loads(path.read_text(encoding='utf-8'))
        meta['metadata_revision']=revision
        meta['review_context']='reviews/new_team_data_v1.json'
        meta['review_context_sha256']=file_hash(review_path)
        meta['supplement_updated_by']='scripts/review_new_team_data.py'
        meta['service_use_allowed']=False
        if meta['model_id']=='yield_prediction':
            meta['new_team_data_review']=dict(training_unchanged=True,weights_unchanged=True,
                received_notebook=summary['notebook_versions']['incoming']['path'],
                corrected_inference_protocol=summary['notebook_versions']['corrected_review_version'],
                confirmed_header_unit_conversions=['생장길이 mm→cm','화방높이 mm→cm','줄기직경 mm 유지'],
                supply_mapping_confirmed=False,period_confirmed=False,
                storage_status='research_only; no operational inference')
        write_json(path,meta)
    entries=[item for item in active['files'] if item['path']!='reviews/new_team_data_v1.json']
    for item in entries:
        item['sha256']=file_hash(base/item['path'])
        if item['path'].endswith('metadata.json'):
            item['metadata_revision']=revision
            item['updated_by']='scripts/review_new_team_data.py'
    entries.append(dict(path='reviews/new_team_data_v1.json',sha256=file_hash(review_path),model_id='supplemental_review',
                        variant=None,model_version='0.1.0-research',generator='scripts/review_new_team_data.py'))
    active.update(files=entries,metadata_revision=revision,service_use_allowed=False,
                  updated_at=datetime.now(timezone.utc).isoformat(),history=history.relative_to(base).as_posix())
    write_json(manifest,active)
    weight_after={p.relative_to(base).as_posix():file_hash(p) for p in base.rglob('*.joblib') if 'history' not in p.parts}
    assert weight_before==weight_after
    return dict(metadata_revision=revision,model_version='0.1.0-research',weights_unchanged=True,
                weight_hashes=weight_after,history=history.relative_to(root).as_posix(),
                original_catalog_sha256=archived['artifact_manifest.json'],active_catalog_sha256=file_hash(manifest),
                model_files_retrained=False,service_use_allowed=False)

"""5-7 대리 분류 테스트. 기준표 입력 fixture/모의 오류는 실제 농가 정답·진단과 분리한다."""
from copy import deepcopy
from dataclasses import replace,asdict
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from src.artifacts.runtime import load_internal_model,file_hash
from src.benchmark import preprocess,select_reference
from src.web_service import validate_input
from src.yield_research import prepare_test_input,predict_research_test,load_yield_bundle,FEATURES as YIELD_FEATURES
from src.growth_research import (VARIANTS,ROOT_FILES,VARIANT_FILES,GROWTH_MENU,GrowthTestInput,
    load_growth_bundle,prepare_growth_input,growth_input_domain,predict_growth_test,inspect_growth_model,
    confusion_figure,importance_figure,metrics_table,GrowthServiceAdapter,applied_growth_readiness)

ROOT=Path(__file__).resolve().parents[1]


class GrowthResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle=load_growth_bundle(ROOT)
        if not cls.bundle.ready:raise RuntimeError(cls.bundle.message)
        cls.sample=cls.bundle.training.dropna().iloc[0]
        cls.units={s['name']:s['unit'] for s in cls.bundle.metadata['input_schema']}
        cls.frame=preprocess(ROOT/'data')[0]

    def request(self,variant='fixed_stage_centering'):
        r=self.sample
        return prepare_growth_input(self.bundle,variant,r.stage_id,r.condition_id if variant=='original_condition_centering' else None,
                                    r[list(self.bundle.features)].to_dict(),self.units)

    def fixture(self,folder):
        root=Path(folder);(root/'models').mkdir()
        shutil.copytree(ROOT/'models/growth_diagnosis',root/'models/growth_diagnosis')
        shutil.copyfile(ROOT/'models/artifact_manifest.json',root/'models/artifact_manifest.json')
        return root

    def register(self,root):
        path=root/'models/artifact_manifest.json';catalog=json.loads(path.read_text(encoding='utf-8'))
        for entry in catalog['files']:
            file=root/'models'/entry['path']
            if file.exists():entry['sha256']=file_hash(file)
        path.write_text(json.dumps(catalog),encoding='utf-8')

    def app(self,farm=None,chosen=None):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=35)
        app.session_state['menu']=GROWTH_MENU
        if farm:
            app.session_state['farm_record']=farm;app.session_state['chosen_reference_id']=chosen
        app.run();self.assertEqual(len(app.exception),0)
        return app

    def fill(self,app,variant):
        app.selectbox(key='growth_variant').set_value(variant).run()
        app.selectbox(key='growth_stage').set_value(self.sample.stage_id).run()
        if variant=='original_condition_centering':
            app.selectbox(key='growth_condition').set_value(self.sample.condition_id).run()
        app.selectbox(key='growth_sample').set_value(self.sample.reference_id).run()
        app.button(key='growth_load_sample').click().run()
        app.checkbox(key='growth_assumption').check().run()
        self.assertEqual(len(app.exception),0)
        return app

    def test_01_metadata_metrics_labels_and_no_operational_default(self):
        b=self.bundle
        self.assertIsNone(b.metadata['default_variant']);self.assertFalse(b.metadata['service_use_allowed'])
        for v in VARIANTS:
            vm=b.variants[v]['metadata'];m=b.variants[v]['metrics']
            self.assertEqual(m,vm['validation']['metrics'])
            self.assertEqual(sum(map(sum,m['confusion_matrix'])),len(b.training))
            self.assertEqual(list(vm['output']['classes']),['0','1'])
            self.assertIn('최하위가 아닌',vm['output']['classes']['0'])
            self.assertFalse(vm['label_definition']['real_growth_abnormality_labels'])
            self.assertFalse(vm['service_use_allowed'])

    def test_02_both_predictions_and_preprocessing_match_saved_pipeline_without_fit(self):
        for v in VARIANTS:
            with self.subTest(variant=v),patch('sklearn.ensemble.RandomForestClassifier.fit',side_effect=AssertionError('재학습 금지')):
                request=self.request(v);result=predict_growth_test(ROOT,request,assumptions_confirmed=True)
                self.assertEqual(result.status,'research_only')
                model=load_internal_model(ROOT,'growth_diagnosis',variant=v,allow_research=True)
                X=pd.DataFrame([result.output['actual_pipeline_input']])
                np.testing.assert_allclose(list(result.output['class_probabilities'].values()),model.predict_proba(X)[0],rtol=0,atol=1e-12)
                self.assertEqual(result.output['predicted_class'],int(model.predict(X)[0]))
                expected=model.named_steps['center'].transform(X)
                np.testing.assert_allclose(list(result.output['centered_values'].values()),expected.iloc[0],rtol=0,atol=1e-12)
                np.testing.assert_allclose(list(result.output['transformed_values'].values()),model.named_steps['imputer'].transform(expected)[0],rtol=0,atol=1e-12)

    def test_03_saved_imputer_and_single_row_transform_are_batch_invariant(self):
        for v in VARIANTS:
            model=load_internal_model(ROOT,'growth_diagnosis',variant=v,allow_research=True)
            X=self.bundle.training.copy()
            np.testing.assert_allclose(model.predict_proba(X.iloc[[2]]),model.predict_proba(X)[[2]],rtol=0,atol=1e-12)
            # 저장 전처리 자체의 결측 기능 확인. 웹 테스트에서 결측 추론을 허용하는 것이 아니다.
            X=X.iloc[[2]].copy();X.loc[X.index[0],'growth_length']=np.nan
            centered=model.named_steps['center'].transform(X)
            transformed=model.named_steps['imputer'].transform(centered)
            self.assertEqual(transformed[0,0],self.bundle.variants[v]['imputer']['training_medians'][0])

    def test_04_runtime_python_or_package_mismatch_blocks_inference(self):
        with patch('src.yield_research.platform.python_version_tuple',return_value=('3','13','0')):
            self.assertEqual(predict_growth_test(ROOT,self.request(),assumptions_confirmed=True).status,'runtime_unavailable')
            self.assertEqual(inspect_growth_model(ROOT,'fixed_stage_centering').status,'load_error')
        with patch('src.yield_research.importlib.metadata.version',return_value='wrong'):
            self.assertEqual(predict_growth_test(ROOT,self.request(),assumptions_confirmed=True).status,'runtime_unavailable')

    def test_05_explicit_model_and_context_required(self):
        values=self.sample[list(self.bundle.features)].to_dict()
        for variant,stage,condition in [(None,self.sample.stage_id,None),('fixed_stage_centering','early',None),
            ('original_condition_centering',self.sample.stage_id,'unknown-condition'),
            ('fixed_stage_centering',self.sample.stage_id,self.sample.condition_id)]:
            with self.subTest(variant=variant),self.assertRaises(ValueError):
                prepare_growth_input(self.bundle,variant,stage,condition,values,self.units)

    def test_06_required_values_units_physical_bounds_zero_and_bad_numbers(self):
        values=self.sample[list(self.bundle.features)].to_dict()
        cases=[{}, {**values,'growth_length':None},{**values,'growth_length':'-'},{**values,'co2':True},
               {**values,'co2':float('inf')},{**values,'co2':'bad'},{**values,'co2':-1},
               {**values,'day_humidity':101},{**values,'irrigation_ph':15}]
        for data in cases:
            with self.subTest(data=data),self.assertRaises(ValueError):
                prepare_growth_input(self.bundle,'fixed_stage_centering',self.sample.stage_id,None,data,self.units)
        with self.assertRaises(ValueError):prepare_growth_input(self.bundle,'fixed_stage_centering',self.sample.stage_id,None,values,{**self.units,'inflorescence_height':'mm'})
        request=prepare_growth_input(self.bundle,'fixed_stage_centering',self.sample.stage_id,None,{**values,'co2':0},self.units)
        self.assertEqual(request.values[self.bundle.features.index('co2')],0)
        self.assertEqual(growth_input_domain(self.bundle,request)[0],'out_of_range')

    def test_07_missing_condition_mean_and_outside_context_range_are_held(self):
        means=self.bundle.variants['original_condition_centering']['means']
        missing=means.index[means.isna().any(axis=1)][0]
        stage=self.bundle.training.loc[self.bundle.training.condition_id.eq(missing),'stage_id'].iloc[0]
        request=prepare_growth_input(self.bundle,'original_condition_centering',stage,missing,
                                    self.sample[list(self.bundle.features)].to_dict(),self.units)
        self.assertEqual(predict_growth_test(ROOT,request,assumptions_confirmed=True).status,'missing_reference')
        values=self.sample[list(self.bundle.features)].to_dict();values['growth_length']=1e6
        request=prepare_growth_input(self.bundle,'fixed_stage_centering',self.sample.stage_id,None,values,self.units)
        result=predict_growth_test(ROOT,request,assumptions_confirmed=True)
        self.assertEqual(result.status,'out_of_range');self.assertIsNone(result.output)

    def test_08_actual_farm_and_assumption_paths_blocked(self):
        self.assertEqual(predict_growth_test(ROOT,self.request()).status,'assumption_required')
        farm=validate_input('mid_01_02',1400,5,{})
        for value in [farm,{},replace(self.request(),input_kind='actual_farm')]:
            self.assertEqual(predict_growth_test(ROOT,value,assumptions_confirmed=True).status,'invalid_input')
        response=GrowthServiceAdapter(self.bundle).analyse(farm)
        self.assertEqual(response.status,'service_blocked');self.assertIsNone(response.output)

    def test_09_importance_class_order_and_selected_evaluation_are_exact(self):
        table=metrics_table(self.bundle)
        for i,v in enumerate(VARIANTS):
            info=inspect_growth_model(ROOT,v)
            self.assertEqual(info.status,'research_info')
            model=load_internal_model(ROOT,'growth_diagnosis',variant=v,allow_research=True)
            self.assertEqual(info.output['classes'],list(model.classes_))
            np.testing.assert_array_equal([r['importance'] for r in info.output['importances']],model.named_steps['classifier'].feature_importances_)
            self.assertEqual(table.iloc[i].f1,self.bundle.variants[v]['metrics']['f1'])
            np.testing.assert_array_equal(confusion_figure(self.bundle,v).data[0].z,self.bundle.variants[v]['metrics']['confusion_matrix'])
            self.assertEqual(len(importance_figure(info.output).data[0].y),len(self.bundle.features))

    def test_10_reversed_model_classes_are_rejected(self):
        model=load_internal_model(ROOT,'growth_diagnosis',variant='fixed_stage_centering',allow_research=True)
        model.named_steps['classifier'].classes_=np.array([1,0])
        with patch('src.artifacts.runtime.load_internal_model',return_value=model):
            self.assertEqual(inspect_growth_model(ROOT,'fixed_stage_centering').status,'load_error')
            self.assertNotEqual(predict_growth_test(ROOT,self.request(),assumptions_confirmed=True).status,'research_only')

    def test_11_missing_tampered_and_corrupt_files_gracefully_blocked(self):
        for name in ['metadata.json','evaluation.json','fixed_stage_centering/model.joblib']:
            with self.subTest(name=name),TemporaryDirectory() as folder:
                root=self.fixture(folder);(root/'models/growth_diagnosis'/name).unlink()
                self.assertEqual(load_growth_bundle(root).status,'missing')
        with TemporaryDirectory() as folder:
            root=self.fixture(folder);path=root/'models/growth_diagnosis/fixed_stage_centering/model.joblib'
            path.write_bytes(b'corrupt_internal_test_fixture')
            self.assertEqual(load_growth_bundle(root).status,'invalid')
            self.register(root)
            self.assertEqual(inspect_growth_model(root,'fixed_stage_centering').status,'load_error')

    def test_12_invalid_metrics_labels_units_default_or_reference_stats(self):
        for change in ['metrics','classes','default','means']:
            with self.subTest(change=change),TemporaryDirectory() as folder:
                root=self.fixture(folder);parent=root/'models/growth_diagnosis'
                if change=='default':
                    path=parent/'metadata.json';m=json.loads(path.read_text(encoding='utf-8'));m['default_variant']='fixed_stage_centering'
                elif change=='means':
                    path=parent/'fixed_stage_centering/reference_means.csv';d=pd.read_csv(path);d.iloc[0,1]+=1;d.to_csv(path,index=False)
                    self.register(root);self.assertEqual(load_growth_bundle(root).status,'invalid');continue
                else:
                    path=parent/'fixed_stage_centering/metadata.json';m=json.loads(path.read_text(encoding='utf-8'))
                    if change=='classes':m['output']['classes']['1']='실제 병해'
                    else:m['validation']['metrics']['f1']=.99
                path.write_text(json.dumps(m),encoding='utf-8');self.register(root)
                self.assertEqual(load_growth_bundle(root).status,'invalid')

    def test_13_result_json_contract_and_actual_pipeline_inputs(self):
        for v in VARIANTS:
            result=predict_growth_test(ROOT,self.request(v),assumptions_confirmed=True)
            payload=json.loads(json.dumps(asdict(result),ensure_ascii=False))
            out=payload['output']
            self.assertEqual(out['class_order'],[0,1]);self.assertTrue(out['assumption']);self.assertTrue(out['limitations'])
            self.assertFalse(out['actual_farm_inference']);self.assertFalse(out['service_use_allowed'])
            self.assertEqual(len(out['transformed_values']),14)
            self.assertEqual(set(out['actual_pipeline_input']),set(self.bundle.features)|{'stage_id'}|({'condition_id'} if v=='original_condition_centering' else set()))
            self.assertEqual(payload['model_version'],self.bundle.metadata['model_version'])

    def test_14_ui_no_default_model_no_automatic_inference(self):
        with patch('src.growth_research_ui.predict_growth_test',side_effect=AssertionError('자동 추론 금지')):
            app=self.app()
        self.assertIsNone(app.selectbox(key='growth_variant').value)
        self.assertEqual(len(app.number_input),0)
        self.assertNotIn('farm_record',app.session_state)
        self.assertNotIn('growth_test_result',app.session_state)

    def test_15_ui_both_models_execute_and_download(self):
        for v in VARIANTS:
            with self.subTest(variant=v):
                app=self.fill(self.app(),v)
                self.assertFalse(app.button(key='growth_run').disabled)
                app.button(key='growth_run').click().run()
                self.assertEqual(len(app.exception),0)
                self.assertEqual(app.session_state['growth_test_result'][2].status,'research_only')
                self.assertEqual(len(app.get('download_button')),1)
                app.button(key='growth_load_importance').click().run()
                self.assertEqual(app.session_state['growth_importance'][2].status,'research_info')

    def test_16_input_model_and_reference_changes_clear_previous_output(self):
        app=self.fill(self.app(),'fixed_stage_centering');app.button(key='growth_run').click().run()
        app.number_input(key='growth_value_growth_length').set_value(1e6).run()
        self.assertNotIn('growth_test_result',app.session_state);self.assertTrue(app.button(key='growth_run').disabled)
        app.selectbox(key='growth_variant').set_value('original_condition_centering').run()
        self.assertNotIn('growth_test_result',app.session_state)
        self.assertIsNone(app.selectbox(key='growth_stage').value)
        self.assertTrue(all(n.value is None for n in app.number_input))
        app=self.fill(app,'original_condition_centering');app.button(key='growth_run').click().run()
        choices=list(app.selectbox(key='growth_condition').options)
        alternate=next(k for k in choices if k!=self.sample.condition_id)
        app.selectbox(key='growth_condition').set_value(alternate).run()
        self.assertNotIn('growth_test_result',app.session_state)
        self.assertFalse(app.checkbox(key='growth_assumption').value)

    def test_17_navigation_and_reset_preserve_farm_and_chosen_candidate(self):
        farm=validate_input('mid_11_12',1110,11.2,{'co2':400})
        chosen=select_reference(self.frame,farm.stage_id,1110,11.2).candidates.reference_id.iloc[-1]
        app=self.fill(self.app(farm,chosen),'fixed_stage_centering');app.button(key='growth_run').click().run()
        app.button(key='nav_종합 대시보드').click().run()
        self.assertEqual(app.session_state['farm_record'],farm);self.assertEqual(app.session_state['chosen_reference_id'],chosen)
        self.assertEqual({m.label:m.value for m in app.metric}['생육 이상 진단 결과'],'연구 모델 선택 후 테스트')
        app.button(key='nav_'+GROWTH_MENU).click().run()
        self.assertEqual(app.selectbox(key='growth_variant').value,'fixed_stage_centering')
        self.assertEqual(app.number_input(key='growth_value_growth_length').value,self.sample.growth_length)
        app.button(key='growth_reset').click().run()
        self.assertEqual(len(app.exception),0);self.assertIsNone(app.selectbox(key='growth_variant').value)
        self.assertEqual(app.session_state['farm_record'],farm);self.assertEqual(app.session_state['chosen_reference_id'],chosen)

    def test_18_applied_readiness_uses_existing_comparison_policy(self):
        farm=validate_input('mid_01_02',1400,5,{'co2':400})
        unconfirmed,_=applied_growth_readiness(self.bundle,self.frame,farm)
        self.assertIn('단위 미확인',unconfirmed.loc[unconfirmed['변수'].str.contains('CO'),'기준표 비교 상태'].iloc[0])
        confirmed,_=applied_growth_readiness(self.bundle,self.frame,farm,units_confirmed=True,confirmed_variables=['co2'])
        self.assertIn('비교 가능',confirmed.loc[confirmed['변수'].str.contains('CO'),'기준표 비교 상태'].iloc[0])
        self.assertTrue(confirmed['실제 진단'].str.startswith('제한').all())

    def test_19_ui_artifact_missing_error_and_benchmark_missing_query(self):
        from src.growth_research import GrowthBundle
        with patch('src.growth_research_ui.load_growth_bundle',return_value=GrowthBundle('missing','검증용 분류 모델 누락')):
            app=self.app();self.assertTrue(any('모델 누락' in e.value for e in app.error));self.assertEqual(len(app.metric),0)
        with patch('src.benchmark.preprocess',side_effect=ValueError('검증용 기준표 누락')):
            app=self.app();self.assertEqual(len(app.metric),2)

    def test_20_user_yield_sample_cm_mm_equivalence_is_automatic_only(self):
        # 사용자 보고 PC 입력 재계산. 실제 브라우저/다운로드 내용 확인을 대신하지 않는다.
        bundle=load_yield_bundle(ROOT);units={s['name']:s['unit'] for s in bundle.metadata['input_schema']}
        values=dict(zip(YIELD_FEATURES,[932,9.45,19.45]))
        cm=prepare_test_input(values,units,bundle)
        mm=prepare_test_input({**values,'inflorescence_height':194.5},{**units,'inflorescence_height':'mm'},bundle)
        a=predict_research_test(ROOT,cm,assumptions_confirmed=True)
        b=predict_research_test(ROOT,mm,assumptions_confirmed=True)
        self.assertAlmostEqual(a.output['value'],b.output['value'],places=12)
        self.assertEqual(f"{a.output['value']:.3f}",'2.051')

    def test_21_missing_render_metadata_or_invalid_runtime_schema_is_blocked(self):
        for change in ['environment','explanation','imputer']:
            with self.subTest(change=change),TemporaryDirectory() as folder:
                root=self.fixture(folder);parent=root/'models/growth_diagnosis'
                if change=='environment':
                    for path in [parent/'metadata.json',*[parent/v/'metadata.json' for v in VARIANTS]]:
                        m=json.loads(path.read_text(encoding='utf-8'));m['environment']['python']=3.12
                        path.write_text(json.dumps(m),encoding='utf-8')
                elif change=='explanation':
                    path=parent/'fixed_stage_centering/metadata.json';m=json.loads(path.read_text(encoding='utf-8'))
                    del m['inference_difference_from_cv'];path.write_text(json.dumps(m),encoding='utf-8')
                else:
                    path=parent/'fixed_stage_centering/imputer_statistics.json';m=json.loads(path.read_text(encoding='utf-8'))
                    m['training_medians']=[];path.write_text(json.dumps(m),encoding='utf-8')
                self.register(root);self.assertEqual(load_growth_bundle(root).status,'invalid')


if __name__=='__main__':unittest.main()

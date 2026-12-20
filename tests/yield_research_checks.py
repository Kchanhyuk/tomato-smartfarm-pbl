"""5-6 테스트 전용 입력 검증. 모든 입력 fixture는 실제 농가 관측/성능 평가와 분리한다."""
from copy import deepcopy
from dataclasses import replace
from itertools import product
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from streamlit.testing.v1 import AppTest

from src.artifacts.runtime import load_internal_model, file_hash
from src.benchmark import preprocess, select_reference
from src.web_service import validate_input
from src.model_contracts import model_status
from src.yield_research import (FEATURES,FILES,YIELD_MENU,TestInput,load_yield_bundle,runtime_status,
    prepare_test_input,input_domain,predict_research_test,YieldServiceAdapter,training_statistics,
    distribution_figures,evaluation_table,farm_readiness,yield_dashboard_status)

ROOT=Path(__file__).resolve().parents[1]


class YieldResearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle=load_yield_bundle(ROOT)
        if not cls.bundle.ready:
            raise RuntimeError(cls.bundle.message)
        cls.units={s['name']:s['unit'] for s in cls.bundle.metadata['input_schema']}
        cls.sample=cls.bundle.training[list(FEATURES)].iloc[0].to_dict()

    def request(self):
        return prepare_test_input(self.sample,self.units,self.bundle)

    def fixture(self,folder):
        root=Path(folder)
        (root/'models/yield_prediction').mkdir(parents=True)
        for name in FILES:
            shutil.copyfile(ROOT/'models/yield_prediction'/name,root/'models/yield_prediction'/name)
        shutil.copyfile(ROOT/'models/artifact_manifest.json',root/'models/artifact_manifest.json')
        return root

    def register(self,root):
        path=root/'models/artifact_manifest.json'
        data=json.loads(path.read_text(encoding='utf-8'))
        for entry in data['files']:
            file=root/'models'/entry['path']
            if file.exists():entry['sha256']=file_hash(file)
        path.write_text(json.dumps(data),encoding='utf-8')

    def app(self,record=None,chosen=None):
        app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=30)
        app.session_state['menu']=YIELD_MENU
        if record is not None:
            app.session_state['farm_record']=record
            app.session_state['chosen_reference_id']=chosen
        app.run()
        self.assertEqual(len(app.exception),0)
        return app

    def fill(self,app):
        for key in FEATURES:
            app.number_input(key='yield_test_'+key).set_value(float(self.sample[key])).run()
        app.checkbox(key='yield_test_assumption').check().run()
        return app

    def test_01_stored_evaluation_metadata_and_ranges_match(self):
        b=self.bundle
        saved=json.loads((ROOT/'models/yield_prediction/evaluation.json').read_text(encoding='utf-8'))
        self.assertEqual(b.evaluation,saved)
        self.assertEqual(len(b.training),b.metadata['data']['rows'])
        self.assertFalse(b.metadata['service_use_allowed'])
        for _,r in training_statistics(b).iterrows():
            self.assertEqual(r.minimum,b.metadata['observed_ranges'][r.variable]['min'])
            self.assertEqual(r.maximum,b.metadata['observed_ranges'][r.variable]['max'])

    def test_02_prediction_matches_saved_pipeline_without_fit(self):
        model=load_internal_model(ROOT,'yield_prediction',allow_research=True)
        before=file_hash(ROOT/'models/yield_prediction/model.joblib')
        with patch('sklearn.linear_model.LinearRegression.fit',side_effect=AssertionError('재학습 금지')):
            for index in [0,1,20]:
                values=self.bundle.training[list(FEATURES)].iloc[index].to_dict()
                request=prepare_test_input(values,self.units,self.bundle)
                response=predict_research_test(ROOT,request,assumptions_confirmed=True)
                self.assertEqual(response.status,'research_only')
                expected=float(model.predict(pd.DataFrame([values],columns=FEATURES))[0])
                self.assertAlmostEqual(response.output['value'],expected,places=12)
        self.assertEqual(file_hash(ROOT/'models/yield_prediction/model.joblib'),before)

    def test_03_assumption_and_actual_farm_service_separated(self):
        self.assertEqual(predict_research_test(ROOT,self.request()).status,'assumption_required')
        farm=validate_input('mid_01_02',1400,5,self.sample)
        for payload in [farm,self.sample,replace(self.request(),input_kind='actual_farm')]:
            self.assertEqual(predict_research_test(ROOT,payload,assumptions_confirmed=True).status,'invalid_input')
        response=YieldServiceAdapter().analyse(self.sample)
        self.assertEqual(response.status,'service_blocked')
        self.assertIsNone(response.output)
        self.assertEqual(model_status(YIELD_MENU).status,'not_connected')

    def test_04_units_conversion_and_idempotence(self):
        values={**self.sample,'inflorescence_height':308.89}
        units={**self.units,'inflorescence_height':'mm'}
        request=prepare_test_input(values,units,self.bundle)
        self.assertAlmostEqual(request.values[2],30.889,places=12)
        self.assertEqual(request.values[1],values['stem_diameter'])
        self.assertEqual(request.values[0],values['irrigation_daily'])
        self.assertEqual(prepare_test_input(request,self.units,self.bundle),request)
        self.assertEqual(request.raw_values[2],308.89)
        with self.assertRaises(ValueError):prepare_test_input(request,units,self.bundle)
        for key,unit in [('irrigation_daily','L/day'),('stem_diameter','cm')]:
            with self.assertRaises(ValueError):prepare_test_input(self.sample,{**self.units,key:unit},self.bundle)

    def test_05_missing_nonfinite_invalid_negative_zero_and_number_parsing(self):
        for value in [None,'-',float('nan'),float('inf'),True,'잘못된 숫자',-1]:
            with self.subTest(value=value),self.assertRaises(ValueError):
                prepare_test_input({**self.sample,'irrigation_daily':value},self.units,self.bundle)
        with self.assertRaises(ValueError):prepare_test_input({},self.units,self.bundle)
        zero=prepare_test_input({**self.sample,'irrigation_daily':0},self.units,self.bundle)
        self.assertEqual(zero.values[0],0)
        self.assertEqual(input_domain(self.bundle,zero)[0],'out_of_range')
        parsed=prepare_test_input({**self.sample,'irrigation_daily':'1,000'},self.units,self.bundle)
        self.assertEqual(parsed.values[0],1000)

    def test_06_individual_and_combination_domain_no_clipping(self):
        high=self.bundle.training[list(FEATURES)].max()
        low=self.bundle.training[list(FEATURES)].min()
        outside=prepare_test_input({**self.sample,'irrigation_daily':float(high.iloc[0]+1)},self.units,self.bundle)
        self.assertEqual(predict_research_test(ROOT,outside,assumptions_confirmed=True).status,'out_of_range')
        self.assertEqual(outside.values[0],high.iloc[0]+1)
        candidates=[prepare_test_input(dict(zip(FEATURES,values)),self.units,self.bundle)
                    for values in product(*zip(low.to_list(),high.to_list()))]
        outside_combo=next(r for r in candidates if input_domain(self.bundle,r)[0]=='outside_combination')
        self.assertEqual(predict_research_test(ROOT,outside_combo,assumptions_confirmed=True).status,'outside_combination')
        self.assertEqual(input_domain(self.bundle,self.request())[0],'within_domain')

    def test_07_missing_files_bad_hash_and_corrupt_model_graceful(self):
        for name in ['model.joblib','metadata.json','training_reference.csv']:
            with self.subTest(name=name),TemporaryDirectory() as folder:
                root=self.fixture(folder)
                (root/'models/yield_prediction'/name).unlink()
                self.assertEqual(load_yield_bundle(root).status,'missing')
        with TemporaryDirectory() as folder:
            root=self.fixture(folder)
            (root/'models/yield_prediction/model.joblib').write_bytes(b'invalid_internal_fixture')
            self.assertEqual(load_yield_bundle(root).status,'invalid')
            self.register(root)
            self.assertEqual(predict_research_test(root,self.request(),assumptions_confirmed=True).status,'load_error')

    def test_08_runtime_mismatch_does_not_infer(self):
        with patch('src.yield_research.importlib.metadata.version',return_value='wrong-version'):
            self.assertFalse(runtime_status(self.bundle)[0])
            self.assertEqual(predict_research_test(ROOT,self.request(),assumptions_confirmed=True).status,'runtime_unavailable')
            self.assertEqual(yield_dashboard_status(ROOT)[0],'연구 결과 조회 가능')

    def test_09_policy_schema_evaluation_or_range_errors(self):
        for field in ['policy','unit','evaluation','range']:
            with self.subTest(field=field),TemporaryDirectory() as folder:
                root=self.fixture(folder)
                path=root/'models/yield_prediction/metadata.json'
                meta=json.loads(path.read_text(encoding='utf-8'))
                if field=='policy':meta['service_use_allowed']=True
                if field=='unit':meta['input_schema'][2]['unit']='mm'
                if field=='range':meta['observed_ranges']['stem_diameter']['max']+=1
                if field=='evaluation':
                    ep=root/'models/yield_prediction/evaluation.json'
                    e=json.loads(ep.read_text(encoding='utf-8'));e['rows']+=1
                    ep.write_text(json.dumps(e),encoding='utf-8')
                path.write_text(json.dumps(meta),encoding='utf-8')
                self.register(root)
                self.assertEqual(load_yield_bundle(root).status,'invalid')

    def test_10_distribution_quantiles_markers_and_matched_evaluation_pairs(self):
        for (key,figure),(_,stats) in zip(distribution_figures(self.bundle,self.request()),training_statistics(self.bundle).iterrows()):
            self.assertAlmostEqual(figure.data[0].q1[0],self.bundle.training[key].quantile(.25))
            self.assertAlmostEqual(figure.data[0].median[0],self.bundle.training[key].median())
            self.assertAlmostEqual(figure.data[0].upperfence[0],stats.maximum)
            self.assertEqual(figure.data[1].x[0],self.sample[key])
        for scheme,key in [('random','random_kfold'),('group','group_kfold')]:
            self.assertEqual(evaluation_table(self.bundle,scheme).iloc[0].mae,self.bundle.evaluation[key]['pooled']['mae'])

    def test_11_negative_and_target_range_outputs_preserved_and_warned(self):
        model=load_internal_model(ROOT,'yield_prediction',allow_research=True)
        for value in [-.25,999.0]:
            with self.subTest(value=value),patch.object(model,'predict',return_value=np.array([value])),\
                    patch('src.artifacts.runtime.load_internal_model',return_value=model):
                result=predict_research_test(ROOT,self.request(),assumptions_confirmed=True)
                self.assertEqual(result.output['value'],value)
                self.assertTrue(result.output['warnings'])
                self.assertIsNone(result.output['aggregation_period'])

    def test_12_output_download_contract(self):
        result=predict_research_test(ROOT,self.request(),assumptions_confirmed=True)
        payload=json.loads(json.dumps(result.output,ensure_ascii=False))
        self.assertEqual(payload['input_kind'],'research_test_only')
        self.assertFalse(payload['actual_farm_inference'])
        self.assertFalse(payload['service_use_allowed'])
        self.assertTrue(payload['assumption']);self.assertTrue(payload['limitations'])
        self.assertEqual(payload['inputs'],self.sample)
        self.assertEqual(result.model_version,self.bundle.metadata['model_version'])

    def test_13_ui_empty_overview_matches_files_and_no_automatic_prediction(self):
        with patch('src.yield_research_ui.predict_research_test',side_effect=AssertionError('자동 추론 금지')):
            app=self.app()
        metrics={m.label:m.value for m in app.metric}
        self.assertEqual(metrics['MAE · 기준표 무작위 CV'],f"{self.bundle.evaluation['random_kfold']['pooled']['mae']:.6f}")
        self.assertEqual(metrics['R² · 기준표 무작위 CV'],f"{self.bundle.evaluation['random_kfold']['pooled']['r2']:.6f}")
        self.assertTrue(app.button(key='yield_test_run').disabled)
        self.assertTrue(all(n.value is None for n in app.number_input))
        self.assertNotIn('farm_record',app.session_state)
        self.assertTrue(any('OOF' in v.value for v in app.info))

    def test_14_ui_explicit_prediction_and_download(self):
        app=self.fill(self.app())
        self.assertFalse(app.button(key='yield_test_run').disabled)
        app.button(key='yield_test_run').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['yield_test_result'][2].status,'research_only')
        self.assertEqual(len(app.get('download_button')),1)
        app.number_input(key='yield_test_stem_diameter').set_value(0).run()
        self.assertNotIn('yield_test_result',app.session_state)
        self.assertTrue(app.button(key='yield_test_run').disabled)
        self.assertFalse(any(m.label=='연구용 모델 출력' for m in app.metric))

    def test_15_applied_farm_not_copied_test_navigation_and_reset_preserve_farm(self):
        farm=validate_input('mid_11_12',1110,11.2,self.sample)
        frame=preprocess(ROOT/'data')[0]
        chosen=select_reference(frame,farm.stage_id,1110,11.2).candidates.reference_id.iloc[-1]
        app=self.app(farm,chosen)
        self.assertTrue(all(n.value is None for n in app.number_input))
        self.fill(app).button(key='yield_test_run').click().run()
        app.button(key='nav_종합 대시보드').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['farm_record'],farm)
        self.assertEqual(app.session_state['chosen_reference_id'],chosen)
        self.assertEqual({m.label:m.value for m in app.metric}['예상 수확량'],'연구용 테스트 시연 가능')
        self.assertFalse(any(m.label=='연구용 모델 출력' for m in app.metric))
        app.button(key='nav_'+YIELD_MENU).click().run()
        self.assertEqual(app.number_input(key='yield_test_irrigation_daily').value,self.sample['irrigation_daily'])
        app.button(key='yield_test_reset').click().run()
        self.assertEqual(len(app.exception),0)
        self.assertEqual(app.session_state['farm_record'],farm)
        self.assertEqual(app.session_state['chosen_reference_id'],chosen)
        self.assertTrue(all(n.value is None for n in app.number_input))

    def test_16_ui_model_error_and_farm_readiness_never_enables_service(self):
        from src.yield_research import YieldBundle
        with patch('src.yield_research_ui.load_yield_bundle',return_value=YieldBundle('missing','검증용 모델 누락')):
            app=self.app()
            self.assertTrue(any('모델 누락' in e.value for e in app.error))
            self.assertEqual(len(app.metric),0)
        farm=validate_input('mid_01_02',1400,5,self.sample)
        table=farm_readiness(farm,self.bundle,units_confirmed=True,confirmed_variables=FEATURES)
        self.assertTrue(table['실제 추론'].str.startswith('제한').all())

    def test_17_missing_detail_evaluation_schema_is_blocked(self):
        for key in ['mean_fold','nested_group_cv']:
            with self.subTest(key=key),TemporaryDirectory() as folder:
                root=self.fixture(folder)
                path=root/'models/yield_prediction/evaluation.json'
                data=json.loads(path.read_text(encoding='utf-8'))
                if key=='mean_fold':del data['random_kfold'][key]
                else:del data[key]
                path.write_text(json.dumps(data),encoding='utf-8')
                self.register(root)
                self.assertEqual(load_yield_bundle(root).status,'invalid')


if __name__=='__main__':
    unittest.main()

"""승인된 단계 변경은 해시/원문 이력과 대조하고 나머지 보호 파일은 엄격 비교한다.

과거 baseline은 수정하지 않는다. 과거 UI 보존 요구와 현재 승인된 UI 개편을 구분한다.
원자료/모델/분석 함수는 예외 목록에 들어갈 수 없다.
"""
import hashlib
import json

AUTHORIZED_5_5 = frozenset({
    'app.py', 'docs/model_integration_guide.md', 'tests/new_team_data_checks.py',
    'tests/smartfarmkorea_checks.py', 'tests/smartfarmkorea_integration_checks.py',
    'tests/smartfarmkorea_multiscale_checks.py',
})
AUTHORIZED_5_6 = frozenset({'app.py', 'tests/dashboard_checks.py', 'docs/model_integration_guide.md'})
AUTHORIZED_5_7 = frozenset({'app.py', 'docs/model_integration_guide.md'})
AUTHORIZED_6 = frozenset({'app.py', 'docs/model_integration_guide.md', '.gitignore'})
AUTHORIZED_6_FINAL = frozenset({'src/input_ui.py','tests/smartfarmkorea_checks.py'})
AUTHORIZED_7 = frozenset({'app.py','.gitignore','docs/model_integration_guide.md'})
AUTHORIZED_7_5 = frozenset({'app.py','src/input_ui.py'})
AUTHORIZED_8_1 = frozenset({'app.py','src/input_ui.py','.gitignore'})


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assert_preserved(case, root, relative, historical_hash):
    actual = digest(root / relative)
    if actual == historical_hash:
        return
    case.assertIn(relative, AUTHORIZED_5_5 | AUTHORIZED_5_6 | AUTHORIZED_5_7 | AUTHORIZED_6 | AUTHORIZED_6_FINAL | AUTHORIZED_7 | AUTHORIZED_7_5 | AUTHORIZED_8_1, '승인 범위 밖 보호 파일 변경: '+relative)
    expected = historical_hash
    stages = [('5-5','factor_research_change_history.json','web_5_5',AUTHORIZED_5_5,
               'stored_research_view_and_explicit_preservation_history'),
              ('5-6','yield_research_change_history.json','web_5_6',AUTHORIZED_5_6,
               'yield_research_test_ui_and_explicit_preservation_history'),
              ('5-7','growth_research_change_history.json','web_5_7',AUTHORIZED_5_7,
               'growth_proxy_research_ui_and_explicit_preservation_history'),
              ('6','management_change_history.json','management_stage6',AUTHORIZED_6,
               'management_check_view_and_local_knowledge_preservation'),
              ('6-final-integration','farm_management_change_history.json','farm_integration6',AUTHORIZED_6_FINAL,
               'optional_farm_context_and_explicit_registered_test_research_integration'),
              ('7-chatbot','chatbot_change_history.json','chatbot_stage7',AUTHORIZED_7,
               'local_grounded_chat_and_explicit_free_gemini_metadata_selection'),
              ('7-5','chatbot_quality_change_history.json','chatbot_quality_7_5',AUTHORIZED_7_5,
               'shared_applied_session_and_grounded_local_answer_composition'),
              ('8-1','deployment_readiness_change_history.json','deployment_8_1',AUTHORIZED_8_1,
               'restricted_release_and_integrated_readiness_checks')]
    for stage, filename, folder, allowed, reason in stages:
        path = root/'reports'/filename
        if relative not in allowed or not path.exists():
            continue
        receipt = json.loads(path.read_text(encoding='utf-8'))
        case.assertEqual(receipt['stage'], stage)
        case.assertEqual(receipt['reason'], reason)
        entry = receipt['changes'].get(relative)
        if entry is None or entry['before_sha256'] != expected:
            continue
        archive = root/'reports/smartfarmkorea_private'/folder/'originals'/relative
        case.assertTrue(archive.is_file(), '보관 원문 없음')
        case.assertEqual(digest(archive), expected, '보관 원문 불일치')
        expected = entry['after_sha256']
    case.assertEqual(actual, expected, '승인된 변경 이후 보호 파일 변조')

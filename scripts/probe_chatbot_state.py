"""기존 승인 테스트 fixture로 수정 전 메뉴 생명주기를 조사. 실제 농가/외부 API 없음."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from streamlit.testing.v1 import AppTest
from tests.chatbot_checks import ChatbotTests
from src.farm_context import bind_context,applied_context
from src.chatbot_context import build_chat_context

def main():
    ChatbotTests.setUpClass();case=ChatbotTests
    app=AppTest.from_file(str(ROOT/'app.py'),default_timeout=45)
    state={**case.state,'chosen_reference_id':None}
    bind_context(state,case.farm,{'cultivation':'hydro','confirmed':True})
    for k,v in state.items():app.session_state[k]=v
    app.session_state['menu']='AI 농업 챗봇';app.run()
    app.radio(key='chat_engine').set_value('Gemini 생성형 상담').run()
    rows=[]
    for menu in ['농가 데이터 입력','종합 대시보드','우수농가 환경 비교','수확량 영향 요인 분석','수확량 예측','생육 이상 진단','환경관리 개선안','AI 농업 챗봇']:
        app.button(key='nav_'+menu).click().run()
        saved={}
        for key in (*state,'chat_engine','chat_gen_ack'):
            try:saved[key]=app.session_state[key]
            except KeyError:pass
        rows.append(dict(menu=menu,errors=len(app.exception),record_present=saved.get('farm_record')==case.farm,
            units=saved.get('units_confirmed'),definitions=saved.get('confirmed_variables')==case.state['confirmed_variables'],
            cultivation=applied_context(saved,saved.get('farm_record')).cultivation,
            chat_engine=saved.get('chat_engine'),ack_widget_exists='chat_gen_ack' in saved))
    private=ROOT/'reports/smartfarmkorea_private/chatbot_quality_7_5'
    (private/'before_menu_probe.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(rows,ensure_ascii=False,indent=2))
if __name__=='__main__':main()

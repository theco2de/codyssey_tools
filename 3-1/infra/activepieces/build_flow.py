#!/usr/bin/env python3
"""n8n workflow.json 의 Code 노드 원문을 그대로 재사용해 Activepieces 가져오기용 flow.json 을 만든다.

- 트리거: Catch Webhook (동기 응답)
- 분기 3개(Router), AI 호출 4회(OpenAI 'Ask ChatGPT'), Code 단계, Return Response
- OpenAI 연결은 외부 ID(CONN)를 참조한다(키는 파일에 없다. 연결은 사용자가 화면에서 만든다).
"""
import json, os, time

HERE = os.path.dirname(os.path.abspath(__file__))
N8N = os.path.join(HERE, '..', 'n8n', 'workflow.json')
MODEL = os.environ.get('OPENAI_MODEL', 'gpt-4.1-mini')
NOW = '2026-12-14T03:00:00.000Z'
# 화면에서 만든 OpenAI 연결의 externalId(키가 아니라 연결 식별자). 연결을 새로 만들면 이 값을 바꾼다.
CONN = os.environ.get('AP_OPENAI_CONN', 'sG2j5NCwVEA2OMoTdx63y')

wf = json.load(open(N8N))
wf = wf[0] if isinstance(wf, list) else wf
src = {n['name']: n['parameters'].get('jsCode') for n in wf['nodes']}

# ---- n8n 의 $input / $() 를 흉내내는 머리말. 본문(로직)은 n8n 원문 그대로다.
TXT = ("const __wrap = v => (v == null || v === '') ? {} : "
       "{ choices: [{ message: { content: typeof v === 'string' ? v : JSON.stringify(v) } }] };\n")


def code_step(name, display, inputs, body, tail):
    """body: n8n 원문, tail: 결과 변환 코드(마지막 return)."""
    code = ("export const code = async (inputs) => {\n" + TXT
            + "const __run = () => {\n" + body + "\n};\n"
            + "const __out = __run();\n" + tail + "\n};")
    return {
        'name': name, 'skip': False, 'type': 'CODE', 'valid': True,
        'settings': {
            'input': inputs, 'useDeno': True,
            'sourceCode': {'code': code, 'packageJson': '{}'},
            'errorHandlingOptions': {'retryOnFailure': {'value': False}, 'continueOnFailure': {'value': False}},
        },
        'displayName': display, 'lastUpdatedDate': NOW,
    }


def shim(first=None, all_=None, named=None):
    """$input / $('노드') 대체."""
    s = ''
    s += 'const $input = { first: () => ({ json: ' + (first or '{}') + ' }), all: () => ' + (all_ or '[]') + ' };\n'
    s += 'const $ = n => ({ first: () => ({ json: ' + (named or '{}') + '[n] }) });\n'
    return s


def ask(name, display, prompt, system, temperature, max_tokens):
    inp = {
        'auth': "{{connections['" + CONN + "']}}", 'model': MODEL, 'prompt': prompt,
        'roles': [{'role': 'system', 'content': system}],
        'maxTokens': max_tokens, 'temperature': temperature,
        'topP': 1, 'frequencyPenalty': 0,
    }
    return {
        'name': name, 'skip': False, 'type': 'PIECE', 'valid': True,
        'settings': {
            'input': inp, 'pieceName': '@activepieces/piece-openai', 'pieceVersion': '0.13.8',
            'actionName': 'ask_chatgpt',
            'propertySettings': {k: {'type': 'MANUAL'} for k in inp},
            'errorHandlingOptions': {'retryOnFailure': {'value': False}, 'continueOnFailure': {'value': False}},
        },
        'displayName': display, 'lastUpdatedDate': NOW,
    }


def router(name, display, b1_name, cond_ref, children, b2_name='그 밖의 경우'):
    return {
        'name': name, 'skip': False, 'type': 'ROUTER', 'valid': True,
        'children': children,
        'settings': {
            'branches': [
                {'branchName': b1_name, 'branchType': 'CONDITION',
                 'conditions': [[{'operator': 'BOOLEAN_IS_TRUE', 'firstValue': cond_ref}]]},
                {'branchName': b2_name, 'branchType': 'FALLBACK'},
            ],
            'executionType': 'EXECUTE_FIRST_MATCH',
        },
        'displayName': display, 'lastUpdatedDate': NOW,
    }


def chain(steps):
    """steps 를 nextAction 으로 이어 붙인다. 앞 단계가 곧 head."""
    for a, b in zip(steps, steps[1:]):
        a['nextAction'] = b
    return steps[0] if steps else None


# ---------------- 1. 전처리: 웹훅 본문 → 정리
def pre_body():
    s = src['전처리']
    return shim(first='inputs.raw') + s


# 1. 전처리 (n8n '전처리' 원문 재사용). 반환에 is_day / has_free_text 포함.
s1 = code_step('step_1', '전처리', {'raw': '{{trigger.body}}'}, pre_body(),
               'return __out[0].json;')

# 3. AI① 요청문 해석 (분기 A 참 가지)
AI1_SYSTEM = ('여행 요청 접수 도우미. JSON만 출력. 필드: region(문자열 또는 null), tastes(문자열 배열), '
              'avoid_food(문자열 배열), pace(slow|normal), summary(한 문장). 자유 요청문에서만 뽑는다.')
s3 = ask('step_3', 'AI① 요청문 해석', '{{step_1.자유요청}}', AI1_SYSTEM, 0, 400)
s2 = router('step_2', '분기A 자유요청 있음?', '자유요청 있음', '{{step_1.has_free_text}}', [s3, None],
            '자유요청 없음')

# 4. 조건 확정
conf_body = shim(first='__wrap(inputs.ai_text)', named='{ "전처리": inputs.base }') + src['조건 확정']
s4 = code_step('step_4', '조건 확정', {'base': '{{step_1}}', 'ai_text': '{{step_3}}'}, conf_body,
               'const o = __out[0].json; o.is_day = o.nights === 0; return o;')

# 6/7. 프롬프트 생성(당일/숙박) — 3개 item 을 {A,B,C} 객체로 바꾼다
PROMPT_TAIL = ('const r = {}; for (const it of __out) r[it.json.course_id] = { system: it.json.system, prompt: it.json.prompt }; '
               'return r;')
s6 = code_step('step_6', '프롬프트 생성(당일)', {'in': '{{step_4}}'},
               shim(first='inputs.in') + src['프롬프트 생성(당일)'], PROMPT_TAIL)
s7 = code_step('step_7', '프롬프트 생성(숙박)', {'in': '{{step_4}}'},
               shim(first='inputs.in') + src['프롬프트 생성(숙박)'], PROMPT_TAIL)
s5 = router('step_5', '분기B 당일?', '당일', '{{step_4.is_day}}', [s6, s7], '숙박')

# 8. 병합 (AP 는 분기 뒤 단계가 양쪽 출력을 모두 참조해야 해서 한 단계 필요)
s8 = {
    'name': 'step_8', 'skip': False, 'type': 'CODE', 'valid': True,
    'settings': {
        'input': {'d': '{{step_6}}', 's': '{{step_7}}'}, 'useDeno': True,
        'sourceCode': {'code': "export const code = async (inputs) => {\n  const d = inputs.d, s = inputs.s;\n  return (d && d.A) ? d : s;\n};",
                       'packageJson': '{}'},
        'errorHandlingOptions': {'retryOnFailure': {'value': False}, 'continueOnFailure': {'value': False}},
    },
    'displayName': '프롬프트 병합', 'lastUpdatedDate': NOW,
}

# 9~11. AI② A·B·C (n8n 은 item 3개를 한 노드가 처리, AP 는 단계 3개)
s9 = ask('step_9', 'AI② 코스 생성 A', '{{step_8.A.prompt}}', '{{step_8.A.system}}', 0.8, 3000)
s10 = ask('step_10', 'AI② 코스 생성 B', '{{step_8.B.prompt}}', '{{step_8.B.system}}', 0.8, 3000)
s11 = ask('step_11', 'AI② 코스 생성 C', '{{step_8.C.prompt}}', '{{step_8.C.system}}', 0.8, 3000)

# 12. 조립·조건반영 판정
asm_body = (shim(first='{}', all_='[{ json: __wrap(inputs.a) }, { json: __wrap(inputs.b) }, { json: __wrap(inputs.c) }]',
                 named='{ "조건 확정": inputs.cond }') + src['조립·조건반영 판정'])
s12 = code_step('step_12', '조립·조건반영 판정',
                {'cond': '{{step_4}}', 'a': '{{step_9}}', 'b': '{{step_10}}', 'c': '{{step_11}}'}, asm_body,
                'const o = __out[0].json; o.all_met = o.unmet.length === 0; return o;')

# 14/15. 결과(전부/일부 반영)
s14 = code_step('step_14', '결과(전부 반영)', {'in': '{{step_12}}'},
                shim(first='inputs.in') + src['결과(전부 반영)'], 'return __out[0].json;')
s15 = code_step('step_15', '결과(일부 반영)', {'in': '{{step_12}}'},
                shim(first='inputs.in') + src['결과(일부 반영)'], 'return __out[0].json;')
s13 = router('step_13', '분기C 전부 반영?', '전부 반영', '{{step_12.all_met}}', [s14, s15], '일부 반영')

# 16. 응답 구성 (두 분기 중 실행된 쪽 선택)
s16 = {
    'name': 'step_16', 'skip': False, 'type': 'CODE', 'valid': True,
    'settings': {
        'input': {'a': '{{step_14}}', 'b': '{{step_15}}'}, 'useDeno': True,
        'sourceCode': {'code': "export const code = async (inputs) => {\n  const a = inputs.a, b = inputs.b;\n  return (a && a.status) ? a : b;\n};",
                       'packageJson': '{}'},
        'errorHandlingOptions': {'retryOnFailure': {'value': False}, 'continueOnFailure': {'value': False}},
    },
    'displayName': '응답 구성', 'lastUpdatedDate': NOW,
}

# 17. Return Response
ret_input = {
    'fields': {'status': 200, 'headers': {}, 'body': '{{step_16}}'},
    'respond': 'stop', 'responseType': 'json',
}
s17 = {
    'name': 'step_17', 'skip': False, 'type': 'PIECE', 'valid': True,
    'settings': {
        'input': ret_input, 'pieceName': '@activepieces/piece-webhook', 'pieceVersion': '0.2.1',
        'actionName': 'return_response',
        'propertySettings': {k: {'type': 'MANUAL'} for k in ret_input},
        'errorHandlingOptions': {'retryOnFailure': {'value': False}, 'continueOnFailure': {'value': False}},
    },
    'displayName': '응답', 'lastUpdatedDate': NOW,
}

head = chain([s1, s2, s4, s5, s8, s9, s10, s11, s12, s13, s16, s17])

trigger_input = {'authType': 'none', 'authFields': {}, 'liveMarkdown': '', 'syncMarkdown': '', 'testMarkdown': ''}
trigger = {
    'name': 'trigger', 'type': 'PIECE_TRIGGER', 'valid': True,
    'settings': {
        'input': trigger_input, 'pieceName': '@activepieces/piece-webhook', 'triggerName': 'catch_webhook',
        'pieceVersion': '0.2.1',
        'propertySettings': {k: {'type': 'MANUAL'} for k in trigger_input},
    },
    'nextAction': head, 'displayName': '웹훅(요청 접수)', 'lastUpdatedDate': NOW,
}

out = {'name': '머뭄 코스 추천 접수 (Activepieces)', 'template': {
    'displayName': '머뭄 코스 추천 접수 (Activepieces)', 'description': '',
    'trigger': trigger, 'schemaVersion': '28', 'valid': True, 'notes': [],
}}
import re
# 이 버전은 단계 결과를 output 아래에 담는다: {{trigger.body}} → {{trigger.output.body}}
REF = re.compile(r'\{\{(trigger|step_\d+)(?=[.}])')
def fix(o):
    if isinstance(o, str):
        return REF.sub(lambda m: '{{' + m.group(1) + '.output', o)
    if isinstance(o, list):
        return [fix(x) for x in o]
    if isinstance(o, dict):
        return {k: fix(v) for k, v in o.items()}
    return o
out = fix(out)
path = os.path.join(HERE, 'flow.json')
json.dump(out, open(path, 'w'), ensure_ascii=False, indent=1)
print('written', path, os.path.getsize(path), 'bytes')

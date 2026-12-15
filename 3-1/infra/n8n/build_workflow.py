#!/usr/bin/env python3
"""머뭄 코스 추천 워크플로우(n8n)를 생성한다. 출력: workflow.json"""
import json, os, sys

PROVIDER = os.environ.get("PROVIDER", "openai")  # openai | anthropic | ollama
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
OPENAI_URL = "https://api.openai.com/v1/chat/completions"

OLLAMA = "http://host.docker.internal:11434/api/chat"
MODEL = "qwen3.5:4b"
CLAUDE_MODEL = "claude-haiku-5-5"
CLAUDE_URL = "https://api.anthropic.com/v1/messages"

PREP = r"""
const raw = $input.first().json;
const b = raw.body || raw;
const day = 86400000;
const nights = Math.round((new Date(b.날짜종료) - new Date(b.날짜시작)) / day);
const meal = b.식사 || {};
const avoid = meal.못먹는것 || [];
// 규칙: 못 먹는 것이 좋아하는 음식보다 우선한다
const likes = (meal.좋아하는 || []).filter(x => !avoid.includes(x));
const free = (b.자유요청 || '').trim();
return [{ json: {
  request_id: b.request_id, source: b.source || 'webhook',
  지역: b.지역, 날짜시작: b.날짜시작, 날짜종료: b.날짜종료,
  인원: b.인원 || {}, 취향: b.취향 || [], 이동: b.이동, 예산: Number(String(b.예산 == null ? '' : b.예산).replace(/[^0-9]/g, '')) || 0,
  숙소: b.숙소 || [], 식사: { 좋아하는: likes, 식단: meal.식단 || [], 못먹는것: avoid },
  자유요청: free, has_free_text: free.length > 0,
  nights, trip_type: nights === 0 ? 'day' : 'stay',
}}];
"""

AI1_SYS = '여행 요청 접수 도우미. JSON만 출력. 필드: region(문자열 또는 null), tastes(문자열 배열), avoid_food(문자열 배열), pace(slow|normal), summary(한 문장). 자유 요청문에서만 뽑는다.'
if PROVIDER == "openai":
    AI1_BODY = ('={ "model": "' + OPENAI_MODEL + '", "response_format": {"type": "json_object"}, "temperature": 0, "max_completion_tokens": 400, '
                '"messages": [{"role": "system", "content": ' + json.dumps(AI1_SYS, ensure_ascii=False) + '}, '
                '{"role": "user", "content": {{ JSON.stringify($json.자유요청) }}}] }')
elif PROVIDER == "anthropic":
    AI1_BODY = ('={ "model": "' + CLAUDE_MODEL + '", "max_tokens": 400, "system": ' + json.dumps(AI1_SYS, ensure_ascii=False) +
                ', "messages": [{"role": "user", "content": {{ JSON.stringify($json.자유요청) }}}] }')
else:
    AI1_BODY = ('={ "model": "' + MODEL + '", "stream": false, "think": false, "format": "json", '
                '"messages": [{"role": "system", "content": ' + json.dumps(AI1_SYS, ensure_ascii=False) + '}, '
                '{"role": "user", "content": {{ JSON.stringify($json.자유요청) }}}], '
                '"options": {"temperature": 0, "num_predict": 300} }')

CONFIRM = r"""
const txtOf = j => (j.choices && j.choices[0] && j.choices[0].message && j.choices[0].message.content) || (j.content && j.content[0] && j.content[0].text) || (j.message && j.message.content) || '';
const jp = t => JSON.parse(t.slice(t.indexOf('{'), t.lastIndexOf('}') + 1));
const base = $('전처리').first().json;
const j = $input.first().json;
let ai = null;
const txt = txtOf(j);
if (txt) {
  try { ai = jp(txt); } catch (e) { ai = { error: 'AI① JSON 파싱 실패' }; }
}
const uniq = a => [...new Set(a)];
return [{ json: { ...base,
  ai_used: !!ai, ai_result: ai,
  ai_tastes: uniq([...(base.취향), ...((ai && ai.tastes) || [])]),
  ai_avoid: uniq([...(base.식사.못먹는것), ...((ai && ai.avoid_food) || [])]),
}}];
"""

PROMPT_TMPL = r"""
const c = $input.first().json;
const nd = c.nights + 1;
const themes = { A: '그 지역 대표 명소와 유명 맛집 위주의 정석 코스', B: '현지인이 가는 골목·로컬 맛집과 숨은 장소 위주(A와 다른 곳)', C: '걷기 적고 한적한 장소 위주의 느긋한 코스(A·B와 다른 곳)' };
const avoid = c.ai_avoid.length ? ' 다음 음식은 메뉴·장소에 절대 넣지 않는다: ' + c.ai_avoid.join(',') + '.' : '';
const likes = (c.식사.좋아하는 || []).length ? ' 식당은 가능하면 ' + c.식사.좋아하는.join(',') + ' 종류.' : '';
const kids = (c.인원 && c.인원.아이) || 0;
const budget = c.예산 ? ' 1인 총예산은 ' + c.예산 + '원이다. 모든 칸의 cost 합(숙소는 1박 비용×박수 포함)이 예산을 넘지 않게 고른다.' : ' 모든 칸에 cost(1인 예상 비용)를 적는다.';
const kid = kids > 0 ? ' 아이 ' + kids + '명 동반: 식당은 아이가 먹을 수 있는 메뉴가 있는 곳만 kid_ok=true로 고르고, 활동도 아이와 함께 가기 적합한 곳으로 한다.' : ' kid_ok는 true로 둔다.';
const slow = c.ai_result && c.ai_result.pace === 'slow' ? ' 걷기를 줄이는 느린 일정: walk가 높음인 장소는 넣지 않는다.' : '';
const cafe = c.ai_tastes.includes('먹고 마시기') ? ' 오후활동 중 1곳은 카페·찻집·빵집·시장 같은 먹고 마시는 곳(kind=카페)으로 한다.' : '';
const stop = '{"slot":"오전활동","kind":"활동","n":"장소명*","info":"어떤 곳인지 25자 이내","why":"추천 이유 25자 이내","min":소요분(숫자),"cost":1인예상비용(원,숫자,무료면0),"walk":"낮음|보통|높음","cuisine":"식사 칸만 음식 종류(한식·중식·양식·카페 등)","kid_ok":true,"menu":"","tags":["취향단어"]}';
const keys = Array.from({ length: nd }, (_, i) => '"' + (i + 1) + '일차":[' + stop + ',...]').join(',');
const rule = nd + '일 여행이므로 정확히 ' + nd + '개의 일차 키(1일차~' + nd + '일차)를 채운다. 각 일차는 정확히 4곳, 순서는 오전활동(kind=활동) → 점심(kind=식사) → 오후활동(kind=활동) → 저녁(kind=식사). 식사 칸은 menu에 대표 메뉴 1개를 적는다. 같은 장소를 다시 넣지 않는다. 장소명은 지도에서 검색 가능한 구체적 상호·지명만 쓰고 \'강릉한식당\' 같은 일반명사는 금지한다.' + cafe + likes + budget + kid + slow + __STAYRULE__;
const system = '너는 여행 코스 추천 에이전트 머뭄이다. 코스 1개만 만든다. ' + rule +
  ' 장소명 끝에 *를 붙인다. 사용자가 고른 취향에 맞으면 tags에 그 취향 단어를 그대로 적는다. 지역에서 실제로 불가능한 취향(예: 내륙의 바다)은 억지로 반영하지 말고 tags에 넣지 않는다. 영업시간·휴무·가격은 쓰지 않는다.' + avoid +
  ' JSON만 출력. 형식: {"name":"코스 이름",' + keys + __STAYFMT__ + '}';
const user = JSON.stringify({ 지역: c.지역, 날짜: c.날짜시작 + '~' + c.날짜종료, 인원: c.인원, 취향: c.ai_tastes, 예산: c.예산, 자유요청: c.자유요청 });
return Object.entries(themes).map(([id, th]) => ({ json: {
  course_id: id, system, prompt: user + ' 코스성격: ' + th,
}}));
"""

def prompt_code(stay):
    if stay:
        sr = "' stay는 숙소 1곳(숙소 조건: ' + ((c.숙소||[]).join(',')||'상관없음') + ').'"
        sf = "',\"stay\":{\"n\":\"숙소명*\",\"type\":\"한옥|호텔|펜션|게스트하우스|기타\",\"cost\":1박1인비용(원),\"info\":\"소개\",\"why\":\"추천 이유\",\"tags\":[]}'"
    else:
        sr = "' 숙소는 넣지 않는다.'"
        sf = "''"
    return PROMPT_TMPL.replace("__STAYRULE__", sr).replace("__STAYFMT__", sf)

ASSEMBLE = r"""
const c = $('조건 확정').first().json;
const items = $input.all();
const txtOf = j => (j.choices && j.choices[0] && j.choices[0].message && j.choices[0].message.content) || (j.content && j.content[0] && j.content[0].text) || (j.message && j.message.content) || '';
const jp = t => JSON.parse(t.slice(t.indexOf('{'), t.lastIndexOf('}') + 1));

const ids = ['A', 'B', 'C'];
const asPlace = p => typeof p === 'string' ? { n: p, tags: [] } : p;
const toDay = day => (Array.isArray(day) ? day : (day && Array.isArray(day.places) ? day.places : [day])).filter(Boolean).map(asPlace);
const courses = items.map((it, i) => {
  try {
    let d = null;
    try { d = jp(txtOf(it.json)); } catch (e) { return { id: ids[i], error: 'JSON 파싱 실패', places: [] }; }
    const dayKeys = Object.keys(d).filter(k => /일차$/.test(k)).sort((x, y) => parseInt(x) - parseInt(y));
    const rawDays = dayKeys.length ? dayKeys.map(k => d[k]) : (Array.isArray(d.days) ? d.days : (Array.isArray(d.places) ? [d.places] : []));
    const days = rawDays.map(toDay);
    const stay = d.stay ? asPlace(d.stay) : null;
    const places = days.flat().concat(stay ? [stay] : []);
    const names = days.flat().map(p => String(p.n || '').replace(/\*/g, '').trim()).filter(Boolean);
    const dup = names.find((x, k) => names.indexOf(x) !== k);
    let err2 = null;
    if (!places.length) err2 = '장소 없음';
    else if (days.length !== c.nights + 1) err2 = '일수 불일치(요청 ' + (c.nights + 1) + '일, 응답 ' + days.length + '일)';
    else if (dup) err2 = '장소 중복(' + dup + ')';
    else if (days.some(dd => dd.filter(p => p.kind === '식사').length < 2)) err2 = '식사 칸 누락';
    return { id: ids[i], name: d.name, days, stay, places, error: err2 };
  } catch (e) { return { id: ids[i], error: '형식 오류: ' + e.message, places: [] }; }
});
const norm = s => String(s).replace(/\s/g, '');
// 취향 반영 판정: 코스마다, '활동 칸'(식사 칸 제외)에 그 취향 태그가 하나 이상 있어야 반영
const hit = (co, t) => co.days.flat().some(p => p.kind !== '식사' && ((p.tags || []).some(g => norm(g).includes(norm(t)) || norm(t).includes(norm(g))) || (t === '먹고 마시기' && p.kind === '카페')));
const unmet = [];
for (const co of courses) if (!co.error) for (const t of c.취향) if (!hit(co, t)) unmet.push(co.id + "안: 취향 '" + t + "' 미반영");
// 제외 음식이 장소명에 들어 있으면 위반 (태그가 아닌 장소명 문자열 검사)
for (const co of courses) for (const a of c.ai_avoid)
  if (co.places.some(p => [p.n, p.menu, p.cuisine, p.info].join(' ').includes(a))) unmet.push(co.id + "안에 제외 음식 '" + a + "' 포함");
// 그 밖의 조건 검증 (모델이 적은 필드를 코드로 확인)
const budget = Number(c.예산) || 0;
const kids = (c.인원 && c.인원.아이) || 0;
const people = ((c.인원 && c.인원.성인) || 0) + kids;
const slowReq = c.ai_result && c.ai_result.pace === 'slow';
const won = n => Number(n).toLocaleString('ko-KR') + '원';
if (budget && budget < (c.nights + 1) * 20000) unmet.push('예산 ' + won(budget) + '은 하루 최소 기준(2만 원)보다 낮아요');
for (const co of courses) if (!co.error) {
  const meals = co.days.flat().filter(p => p.kind === '식사');
  const acts = co.days.flat().filter(p => p.kind !== '식사');
  const all = co.days.flat().concat(co.stay ? [co.stay] : []);
  // 비용 하한 보정: 모델이 비현실적으로 낮게 적은 값을 기준표 하한으로 올린다(표시: cost_adj)
  const FLOOR = { 식사: 7000, 카페: 4000 };
  let adj = 0;
  for (const pl of all) {
    const fl = pl === co.stay ? 30000 : (FLOOR[pl.kind] || 0);
    if ((Number(pl.cost) || 0) < fl) { pl.cost_orig = Number(pl.cost) || 0; pl.cost = fl; pl.cost_adj = true; adj++; }
  }
  co.cost_adjusted = adj;
  co.total_cost = all.reduce((sum, p) => sum + (Number(p.cost) || 0) * (p === co.stay ? c.nights : 1), 0);
  if (budget && co.total_cost > budget) unmet.push(co.id + '안: 예산 초과(추정 ' + won(co.total_cost) + ' > ' + won(budget) + ')');
  for (const l of c.식사.좋아하는) if (!meals.some(m => norm(m.cuisine || '').includes(norm(l)) || norm(m.menu || '').includes(norm(l)))) unmet.push(co.id + "안: 좋아하는 음식 '" + l + "' 미반영");
  if (kids > 0) { const bad = meals.find(m => m.kid_ok !== true); if (bad) unmet.push(co.id + "안: 아이 동반인데 '" + String(bad.n).replace(/\*/g, '') + "'은 아이 이용이 불확실해요"); }
  if (slowReq) { const hard = acts.find(p => p.walk === '높음'); if (hard) unmet.push(co.id + "안: 걷기를 줄여 달라고 했는데 '" + String(hard.n).replace(/\*/g, '') + "'은 걷기 부담이 커요"); }
  co.days.forEach((dd, i) => { const m = dd.reduce((sum, p) => sum + (Number(p.min) || 0), 0); if (m > 720) unmet.push(co.id + '안: ' + (i + 1) + '일차 일정이 너무 길어요(' + m + '분)'); });
  if (c.trip_type === 'stay' && (c.숙소 || []).length && !(co.stay && c.숙소.some(x => norm((co.stay.type || '') + (co.stay.n || '')).includes(norm(x))))) unmet.push(co.id + "안: 숙소 '" + c.숙소.join(',') + "' 미반영");
}
for (const co of courses) if (co.error) unmet.push(co.id + '안 생성 실패(' + co.error + ')');
return [{ json: {
  request_id: c.request_id, trip_type: c.trip_type, nights: c.nights, 지역: c.지역, budget, people,
  ai_used: c.ai_used, ai_summary: (c.ai_result && c.ai_result.summary) || null,
  courses: courses.map(({ places, ...rest }) => rest),
  unmet,
}}];
"""

RESULT = r"""
const r = $input.first().json;
return [{ json: { ...r, status: 'STATUS', message: 'LABEL', notice: '장소는 AI가 만든 예시(*)이며 실제 정보와 다를 수 있어요.' } }];
"""


FORM_NORM = r"""
const f = $input.first().json;
const list = v => Array.isArray(v) ? v : (v ? String(v).split(/[,，]/).map(x => x.trim()).filter(Boolean) : []);
return [{ json: { body: {
  source: 'form',
  request_id: 'F' + Date.now().toString(36),
  지역: f['지역'], 날짜시작: f['출발일'], 날짜종료: f['도착일'],
  인원: { 성인: Number(f['성인'] || 0), 아이: Number(f['아이'] || 0) },
  취향: list(f['취향']), 예산: f['예산(1인 총액, 원)'],
  숙소: list(f['숙소']),
  식사: { 좋아하는: list(f['좋아하는 음식']), 못먹는것: list(f['못 먹는 음식']) },
  자유요청: f['자유 요청'] || '',
}}}];
"""

PAGE = r"""
const r = $input.first().json;
const src = $('전처리').first().json.source;
const e = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const place = p => '<li><b>' + e(p.slot || '') + '</b> ' + e(p.n) + (p.kind === '식사' ? ' 🍽' : '') + (p.min ? ' <small>약 ' + e(p.min) + '분</small>' : '') + (p.cost ? ' <small>약 ' + Number(p.cost).toLocaleString('ko-KR') + '원' + (p.cost_adj ? '(보정)' : '') + '</small>' : '')
  + (p.info ? '<br><span>' + e(p.info) + '</span>' : '') + (p.menu ? '<br><span>대표 메뉴: ' + e(p.menu) + '</span>' : '')
  + (p.why ? '<br><span class="why">추천 이유: ' + e(p.why) + '</span>' : '')
  + (p.tags && p.tags.length ? ' <small>' + p.tags.map(t => '#' + e(t)).join(' ') + '</small>' : '')
  + '<br><small class="chk">영업시간·휴무: 확인 필요</small></li>';
const card = c => {
  if (c.error) return '<section><h3>' + e(c.id) + '안</h3><p class="warn">생성 실패: ' + e(c.error) + '</p></section>';
  const days = (c.days || []).map((d, i) => '<h4>' + (i + 1) + '일차</h4><ul>' + (d.places || d).map(place).join('') + '</ul>').join('');
  const stay = c.stay && c.stay.n ? '<p class="stay">숙소: ' + e(c.stay.n) + (c.stay.info ? ' — ' + e(c.stay.info) : '') + '</p>' : '';
  return '<section><h3>' + e(c.id) + '안 · ' + e(c.name) + '</h3>' + days + stay + (c.total_cost ? '<p class="note">1인 예상 합계(추정): ' + Number(c.total_cost).toLocaleString('ko-KR') + '원' + (r.budget ? ' / 예산 ' + Number(r.budget).toLocaleString('ko-KR') + '원' : '') + '</p>' : '') + '</section>';
};
const unmet = (r.unmet || []).length ? '<div class="warn"><b>맞추지 못한 조건</b><ul>' + r.unmet.map(u => '<li>' + e(u) + '</li>').join('') + '</ul></div>' : '';
const html = '<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>머뭄 코스 추천</title><style>'
 + 'body{font-family:-apple-system,"Apple SD Gothic Neo",sans-serif;max-width:720px;margin:24px auto;padding:0 16px;color:#222;background:#faf8f5}'
 + 'h1{font-size:22px}section{background:#fff;border-radius:12px;padding:12px 18px;margin:12px 0;box-shadow:0 1px 3px #0002}'
 + 'h3{margin:6px 0}h4{margin:10px 0 2px;color:#666}ul{margin:4px 0}small{color:#888}.stay{color:#7a5a2c}'
 + 'li{margin:8px 0}.why{color:#2c6e49}.chk{color:#b35900}.ok{color:#1a7f37}.part{color:#b35900}.warn{background:#fff3e0;border-radius:8px;padding:8px 12px}.note{color:#777;font-size:13px}'
 + '</style></head><body><h1>머뭄 코스 추천 · ' + e(r['지역']) + ' ' + (r.trip_type === 'day' ? '당일' : (r.nights + '박 ' + (r.nights + 1) + '일')) + '</h1>'
 + '<p class="' + (r.status === '전부반영' ? 'ok' : 'part') + '"><b>' + e(r.status) + '</b> · ' + e(r.message) + '</p>'
 + (r.ai_used ? '<p class="note">AI가 읽은 요청: ' + e(r.ai_summary) + '</p>' : '') + (r.people >= 6 ? '<p class="note">' + r.people + '명 단체예요. 식당은 미리 예약하는 것을 권해요.</p>' : '')
 + unmet + (r.courses || []).map(card).join('') + '<p class="note">' + e(r.notice) + '</p></body></html>';
return [{ json: src === 'form'
  ? { body: html, ctype: 'text/html; charset=utf-8' }
  : { body: JSON.stringify(r), ctype: 'application/json; charset=utf-8' } }];
"""

FORM_FIELDS = [
 ("지역","text",None,True), ("출발일","date",None,True), ("도착일","date",None,True),
 ("성인","number",None,True), ("아이","number",None,False),
 ("취향","checkbox",["자연","문화","먹고 마시기","활동"],False),
 ("좋아하는 음식","text",None,False), ("못 먹는 음식","text",None,False),
 ("숙소","checkbox",["한옥","호텔","펜션","게스트하우스"],False),
 ("예산(1인 총액, 원)","number",None,False), ("자유 요청","textarea",None,False),
]
def form_fields():
    out=[]
    for label,t,opts,req in FORM_FIELDS:
        f={"fieldLabel":label,"fieldType":t,"requiredField":req}
        if opts: f["fieldOptions"]={"values":[{"option":o} for o in opts]}
        if t=="number" and label=="성인": f["placeholder"]="2"
        out.append(f)
    return {"values":out}

def code(name, js, pos):
    return {"parameters": {"jsCode": js.strip()}, "name": name, "type": "n8n-nodes-base.code",
            "typeVersion": 2, "position": pos}

def if_expr(name, expr, pos):
    return {"parameters": {"conditions": {
        "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 2},
        "conditions": [{"id": name, "leftValue": expr, "rightValue": "",
                        "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
        "combinator": "and"}, "options": {}},
        "name": name, "type": "n8n-nodes-base.if", "typeVersion": 2.4, "position": pos}

def http(name, body, pos):
    params = {"method": "POST", "sendBody": True, "specifyBody": "json", "jsonBody": body, "options": {"timeout": 120000}}
    if PROVIDER == "openai":
        params.update({"url": OPENAI_URL, "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth"})
    elif PROVIDER == "anthropic":
        params.update({"url": CLAUDE_URL, "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
                       "sendHeaders": True, "headerParameters": {"parameters": [{"name": "anthropic-version", "value": "2023-06-01"}]}})
    else:
        params["url"] = OLLAMA
    node = {"parameters": params, "name": name, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.5,
            "position": pos, "onError": "continueRegularOutput"}
    if PROVIDER != "ollama":
        node["credentials"] = {"httpHeaderAuth": {"id": os.environ.get("CRED_ID", "vi7RJMteIenYyZdP"), "name": "Header Auth account"}}
    return node

if PROVIDER == "openai":
    AI2_BODY = ('={ "model": "' + OPENAI_MODEL + '", "response_format": {"type": "json_object"}, "temperature": 0.8, "max_completion_tokens": 3000, '
                '"messages": [{"role": "system", "content": {{ JSON.stringify($json.system) }}}, '
                '{"role": "user", "content": {{ JSON.stringify($json.prompt) }}}] }')
elif PROVIDER == "anthropic":
    AI2_BODY = ('={ "model": "' + CLAUDE_MODEL + '", "max_tokens": 3000, "system": {{ JSON.stringify($json.system) }}, '
                '"messages": [{"role": "user", "content": {{ JSON.stringify($json.prompt) }}}] }')
else:
    AI2_BODY = ('={ "model": "' + MODEL + '", "stream": false, "think": false, "format": "json", '
                '"messages": [{"role": "system", "content": {{ JSON.stringify($json.system) }}}, '
                '{"role": "user", "content": {{ JSON.stringify($json.prompt) }}}], '
                '"options": {"temperature": 0.4, "num_predict": 1000} }')

nodes = [
    {"parameters": {"httpMethod": "POST", "path": "mumum", "responseMode": "responseNode", "options": {}},
     "name": "웹훅(요청 접수)", "type": "n8n-nodes-base.webhook", "typeVersion": 2.3,
     "position": [0, 300], "webhookId": "mumum-course-request"},
    {"parameters": {"formTitle": "머뭄 · 여행 코스 추천 받기", "formDescription": "조건을 입력하면 코스 3안을 추천해 드려요. (결과까지 5~25초)",
                    "path": "mumum-form", "formFields": form_fields(), "responseMode": "responseNode",
                    "options": {"buttonLabel": "코스 추천 받기", "appendAttribution": False}},
     "name": "폼(요청 입력)", "type": "n8n-nodes-base.formTrigger", "typeVersion": 2.1,
     "position": [0, 500], "webhookId": "mumum-form-request"},
    code("폼 입력 정리", FORM_NORM, [110, 500]),
    code("전처리", PREP, [220, 300]),
    if_expr("분기A 자유요청 있음?", "={{ $json.has_free_text }}", [440, 300]),
    http("AI① 요청문 해석", AI1_BODY, [660, 200]),
    code("조건 확정", CONFIRM, [880, 300]),
    if_expr("분기B 당일?", "={{ $json.nights === 0 }}", [1100, 300]),
    code("프롬프트 생성(당일)", prompt_code(False), [1320, 200]),
    code("프롬프트 생성(숙박)", prompt_code(True), [1320, 400]),
    http("AI② 코스 생성(A·B·C)", AI2_BODY, [1540, 300]),
    code("조립·조건반영 판정", ASSEMBLE, [1760, 300]),
    if_expr("분기C 전부 반영?", "={{ $json.unmet.length === 0 }}", [1980, 300]),
    code("결과(전부 반영)", RESULT.replace("STATUS", "전부반영").replace("LABEL", "조건을 모두 반영한 코스 3안이에요."), [2200, 200]),
    code("결과(일부 반영)", RESULT.replace("STATUS", "일부반영").replace("LABEL", "맞추지 못한 조건이 있어요."), [2200, 400]),
    code("화면 구성", PAGE, [2420, 300]),
    {"parameters": {"respondWith": "text", "responseBody": "={{ $json.body }}",
                    "options": {"responseHeaders": {"entries": [{"name": "Content-Type", "value": "={{ $json.ctype }}"}]}}},
     "name": "응답", "type": "n8n-nodes-base.respondToWebhook", "typeVersion": 1.5, "position": [2640, 300]},
]

edges = [
    ("웹훅(요청 접수)", "전처리", 0), ("폼(요청 입력)", "폼 입력 정리", 0), ("폼 입력 정리", "전처리", 0), ("전처리", "분기A 자유요청 있음?", 0),
    ("분기A 자유요청 있음?", "AI① 요청문 해석", 0), ("분기A 자유요청 있음?", "조건 확정", 1),
    ("AI① 요청문 해석", "조건 확정", 0), ("조건 확정", "분기B 당일?", 0),
    ("분기B 당일?", "프롬프트 생성(당일)", 0), ("분기B 당일?", "프롬프트 생성(숙박)", 1),
    ("프롬프트 생성(당일)", "AI② 코스 생성(A·B·C)", 0), ("프롬프트 생성(숙박)", "AI② 코스 생성(A·B·C)", 0),
    ("AI② 코스 생성(A·B·C)", "조립·조건반영 판정", 0), ("조립·조건반영 판정", "분기C 전부 반영?", 0),
    ("분기C 전부 반영?", "결과(전부 반영)", 0), ("분기C 전부 반영?", "결과(일부 반영)", 1),
    ("결과(전부 반영)", "화면 구성", 0), ("결과(일부 반영)", "화면 구성", 0), ("화면 구성", "응답", 0),
]
connections = {}
for a, b, o in edges:
    conn = connections.setdefault(a, {"main": [[], []]})
    conn["main"][o].append({"node": b, "type": "main", "index": 0})

wf = {"id": "mumumCourse01", "name": "머뭄 코스 추천 접수", "nodes": nodes, "connections": connections,
      "settings": {"executionOrder": "v1"}, "pinData": {}, "active": False}
out = sys.argv[1] if len(sys.argv) > 1 else "workflow.json"
json.dump([wf], open(out, "w"), ensure_ascii=False, indent=2)
print("wrote", out, len(nodes), "nodes")

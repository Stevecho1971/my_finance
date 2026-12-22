// ═══════════════ 투자: 방법론 · 종목 스크리닝 · 통합 신호등 ═══════════════
// 서버(NAS)가 내려준 후보·설정으로 시작해, 화면에서 바꾸는 즉시 ENG(engine.js)로 다시 계산한다.
// '저장'을 누르면 NAS에 보내 모든 화면(신호등·스코어카드·리밸런싱·AI 점검)에 반영된다.
const SAMPLE20 = `한빛통신,통신,4.2,45,0.9,12,55,12,6,N,32000,31000,29500,18,56,576
대성금융지주,금융,5.1,38,0.45,6,8,30,4,N,58000,55000,52000,25,62,1276
서해화학,소재,3.4,32,0.8,11,62,14,5,N,86500,89000,91000,-6,42,2249
미래반도체,IT,1.2,15,2.4,25,70,28,2,N,142000,128000,115000,45,71,5396
청운식품,필수소비재,3.8,40,1.1,14,58,10.5,8,N,47300,46000,45500,9,52,757
동방해운,운송,8.5,75,0.5,4,45,22,0,Y,18900,20500,22000,-22,35,756
가람건설,건설,4.6,28,0.55,7,35,6,3,N,23150,22000,21500,12,58,671
새솔제약,헬스케어,1.8,25,1.6,18,72,13,4,N,65400,63000,60000,21,60,1766
한결전력,유틸리티,5.8,65,0.4,9,25,8,1,Y,21700,21000,20800,4,49,434
우리리츠,리츠,7.4,90,1.0,16,40,55,5,N,5120,5200,5300,-3,45,61
태평기계,산업재,3.1,35,0.7,10.5,51,10.2,3,N,38250,36000,34000,28,64,918
한마음유통,유통,2.6,33,0.65,13,48,4.2,2,N,71200,73000,76000,-12,38,1495
수성모비스,자동차부품,3.9,30,0.6,8,54,7.5,4,N,29800,28000,26500,30,66,834
백두에너지,에너지,4.8,48,1.15,15,50,11,3,N,112500,108000,104000,15,57,2587
나래소프트,IT,0.5,10,4.5,35,80,25,0,N,94000,90000,85000,35,68,3948
강남보험,금융,5.5,42,0.35,5.5,15,9,3,N,81300,78000,74000,22,61,1626
신라섬유,소비재,3.3,55,0.95,21,60,9.5,1,N,12650,13000,13400,-8,41,316
하늘항공,운송,0,0,1.3,0,18,-3,0,Y,9840,10500,11500,-25,33,443
오성철강,소재,4.0,25,0.4,6.5,57,6.5,3,N,267500,255000,248000,10,55,6955
해오름화장품,소비재,3.6,44,1.25,16,66,12,5,N,154000,150000,146000,14,54,3388`;
const CSV_HEAD = '종목,업종,배당수익률,배당성향,PBR,PER,자기자본비율,영업이익률,연속증배연수,배당삭감(Y/N),현재가,60일선,120일선,12개월수익률(%),RSI14,ATR14[,시장(KR/US),종목코드]';
const PROMPT = `아래 기준으로 한국·미국 상장 배당·가치주 후보 20개를 추천하고, 최신 공시 기준 수치를 CSV로만 답해줘. 헤더 없이 한 줄에 한 종목.
형식: 종목,업종,배당수익률(%),배당성향(%),PBR,PER,자기자본비율(%),영업이익률(%),연속증배연수,최근배당삭감(Y/N),현재가,60일이동평균,120일이동평균,12개월수익률(%),RSI14,ATR14,시장(KR 또는 US),종목코드(국내 6자리·미국 티커)
기준(매수/사지 않음): 배당수익률 3~5% / 7% 이상, 배당성향 30~50% / 70% 이상, PBR 0.6~1.2 / 1.8 이상, PER 10~15 / 5 이하·20 초과, 자기자본비율 50% 이상 / 20% 이하, 영업이익률 10% 이상 / 5% 미만, 연속 증배 3년 이상 / 배당 삭감 있음.
업종과 시장이 한쪽에 몰리지 않게 골라줘. 현재가·이동평균·ATR은 국내는 원, 미국은 달러로.`;

function parseCSV(t) {
  return t.trim().split(/\r?\n/).map((l) => l.split(',').map((x) => x.trim())).filter((c) => c.length >= 10 && c[0] && !/^종목/.test(c[0]))
    .map((c) => { const f = (i) => (c[i] === undefined || c[i] === '' ? null : Number(c[i])); const mk = /^us$/i.test(c[16] || '') ? 'US' : 'KR';
      return {n: c[0].slice(0, 40), s: (c[1] || '').slice(0, 40), dy: f(2), po: f(3), pbr: f(4), per: f(5), eq: f(6), opm: f(7), yr: f(8), cut: /^(y|예|있)/i.test(c[9]),
        px: f(10), m60: f(11), m120: f(12), ret: f(13), rsi: f(14), atr: f(15), market: mk, code: (c[17] || '').slice(0, 20)}; })
    .filter((r) => [r.dy, r.po, r.pbr, r.per, r.eq, r.opm, r.yr, r.px].every((v) => v === null || Number.isFinite(v)));
}

// ── 투자 상태 (화면에서 바꾸는 값) ──
function invInit(force) {
  if (S.inv && !force) return S.inv;
  const v = S.v, st = v.meta?.state || {}, ms = v.settings || {};
  S.inv = {
    settings: {weights: {...(ms.weights || {m: 5, q: 5, b: 5, s: 3})}, kelly_fraction: ms.kelly_fraction ?? 0.5, cap_pct: ms.cap_pct ?? v.charter.max_weight_pct, n_pick: ms.n_pick ?? 5, stop_pct: ms.stop_pct ?? 10},
    qual: JSON.parse(JSON.stringify(v.qualitative || st.qualitative || {market: {}, stocks: {}})),
    picks: [...(st.picks || v.picks || [])], myBuys: {...(st.my_buys || {})},
    candidates: (st.candidates || v.universe.filter((r) => r.source === 'csv')).map((r) => ({...r})),
    dirty: false, onlyPass: false, sort: 'score', src: 'all', csvMsg: '',
  };
  S.inv.qual.market = S.inv.qual.market || {}; S.inv.qual.stocks = S.inv.qual.stocks || {};
  return S.inv;
}
function universe() {
  const I = invInit(), watch = S.v.universe.filter((r) => r.source !== 'csv'), names = new Set(watch.map((r) => r.n));
  return [...watch, ...I.candidates.filter((c) => !names.has(c.n)).map((c) => ({...c, source: 'csv', cur: c.market === 'US' ? 'USD' : 'KRW'}))];
}
let _calcKey = '', _calc = null;
function calc() {
  const I = invInit(), u = universe(), hold = S.v.meta?.state?.holdings || {};
  const own = {...I.myBuys}; for (const [n, h] of Object.entries(hold)) if (h && h.avg) own[n] = h.avg;
  const key = JSON.stringify([u, I.qual, I.settings, own, S.v.meta?.state?.price_overrides, S.v.asof]);
  if (key === _calcKey) return _calc;
  _calcKey = key; _calc = ENG.run(u, I.qual, I.settings, own, S.v.meta?.state?.price_overrides || {}, S.v.charter);
  _calc.own = own; _calc.by = Object.fromEntries(_calc.results.map((o) => [o.r.n, o]));
  return _calc;
}
const fmtV = (r, x) => (r[x.k] == null ? '-' : x.k === 'yr' ? (r.cut ? '삭감' : r.yr + '년') : r[x.k] + (x.u === '배' ? '배' : '%'));
const srcTag = (r) => (r.source === 'csv' ? '<span class="pill c-m" style="font-size:11px">CSV 후보</span>' : '');
const mkTag = (m) => `<span class="mk-${m}" style="font-size:11px;font-weight:700">${m === 'US' ? '해외' : '국내'}</span>`;
function markDirty() { S.inv.dirty = true; }
function saveBar() {
  return S.inv.dirty ? `<div class="banner b-i"><span style="flex:1 1 300px">바꾼 내용은 이 화면에서 바로 계산됩니다. 저장하면 NAS에 반영되어 스코어카드·리밸런싱·AI 점검·자동 계산에도 쓰입니다.</span>
    <button class="btn pri" data-act="invSave">NAS에 저장</button><button class="btn" data-act="invUndo">되돌리기</button></div>` : '';
}
async function invSave() {
  const I = S.inv;
  const body = {method_settings: I.settings, qualitative: I.qual, picks: I.picks, my_buys: I.myBuys,
    candidates: I.candidates.map(({n, s, dy, po, pbr, per, eq, opm, yr, cut, px, m60, m120, ret, rsi, atr, market, code}) => ({n, s, dy, po, pbr, per, eq, opm, yr, cut, px, m60, m120, ret, rsi, atr, market: market || 'KR', code: code || ''}))};
  const v = await api('/api/v3/state', {method: 'PUT', body: JSON.stringify(body)});
  S.v = v; invInit(true); toast('저장했습니다. 모든 화면에 반영됩니다.'); render();
}

// ═══════════════ 투자 방법론 ═══════════════
function vMethod() {
  const v = S.v, I = invInit(), W = ENG.normW(I.settings.weights), ch = v.charter;
  const pct0 = (x) => Math.round(x * 100) + '%';
  return header('나의 투자 방법론', '주식을 사기 전에 반드시 숫자를 본다') + `
  <section class="grid" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr))">
    ${[['20', '후보 종목을 추천받아 같은 7개 지표로 수치를 모은다', 'screen'], ['7', '지표마다 매수·중립·사지 않음으로 판정, 하나라도 사지 않음이면 제외', 'screen'],
       ['4', '배당·가치·퀀트·버핏·정성 4개 방법론 점수와 가격을 가중평균', 'signal'], ['3~5', '통합 점수 상위에서 업종·시장이 겹치지 않게 최종 선택', 'signal']].map(([n, t, go]) =>
      `<a class="card" href="#" data-go="${go}" style="text-decoration:none;color:inherit"><b style="font-size:30px;color:var(--ac);line-height:1.1">${n}</b><span>${t}</span></a>`).join('')}
  </section>
  <section class="card"><h2>판정 기준표 (배당·가치)</h2>
    <div class="scroll"><table class="t"><thead><tr><th>항목</th><th class="l">매수</th><th class="l">사지 않음</th></tr></thead><tbody>
    ${ENG.RULES.map((x) => `<tr><td>${x.l}</td><td class="l c-g bold">${x.b}</td><td class="l c-r bold">${x.a}</td></tr>`).join('')}</tbody></table></div>
    <div class="row sub"><span class="pill c-g">매수 구간 2점</span><span class="pill c-m">중립 1점</span><span class="pill c-r">사지 않음 0점 · 제외</span><span>만점 14점 → 100점 환산 · 13점 이상 '매수 후보'</span></div>
    <p class="sub" style="margin:0">투자원칙: 국내 종목은 기준표에서 걸리면 Risk Gate G1 실패(회피), 해외 종목은 성장주가 많아 경고로만 봅니다. 금융업은 자기자본비율을 판정에서 뺍니다.</p></section>
  <section class="grid" style="grid-template-columns:repeat(auto-fit,minmax(240px,1fr))">
    ${[['배당·가치', W.m, '기준표 7개 지표', '매수 구간 = 배당수익률 3~5%·PER 10~15배·PBR 0.6~1.2배를 동시에 만족하는 주가의 중간값 · 매도 = PER 20배·PBR 1.8배 도달가'],
       ['퀀트·차트·소프', W.q, '가치 30 · 퀄리티 25 · 모멘텀 25 · 추세 20 (후보 간 순위)', '매수 = 60일선 눌림목 · 매도 = 60일선 + ATR×4 · 손절 = 진입가 − ATR×2'],
       ['버핏 가치투자', W.b, 'ROE 30 · 재무 안정성 20 · 해자 20 · 꾸준함 15 · 안전마진 15', '내재가치 = EPS×(1+g)÷(10%−g) · 매수 = 내재가치 75% · 매도 = 150% · 손절 = 진입가 −25%'],
       ['정성 점검', W.s, '50점에서 종목 플래그 가감(×2)', '시장 국면(과열·중립·공포)으로 매수·매도·손절가와 주식 비중 조정']].map(([t, w, sc, pr]) =>
      `<div class="card"><div class="row between"><h2>${t}</h2><b class="pill" style="color:var(--ac)">${pct0(w)}</b></div><span class="sub">점수 · ${sc}</span><span style="font-size:13px">${pr}</span></div>`).join('')}
  </section>
  <section class="card"><h2>투자원칙과 연결</h2>
    <ul style="margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px;font-size:14px">
      <li><b>손절가</b> = 방법론 가중평균 손절가와 기준가(평균 매수가 또는 내 매수가, 없으면 진입가) −${ch.stop_pct}% 중 높은 값</li>
      <li><b>종목당 비중</b> 켈리 계산값과 상관없이 최대 ${ch.max_weight_pct}% · <b>주식 합계</b>는 시장 국면 상한과 ${100 - ch.cash_pct}%(현금 ${ch.cash_pct}%) 중 작은 값</li>
      <li><b>시장 배분</b> 국내 ${ch.market_targets?.KR ?? '-'}% · 해외 ${ch.market_targets?.US ?? '-'}% · 현금 ${ch.cash_pct}% · 계좌 MDD −${ch.mdd_pct}%</li>
      <li><b>9대 Risk Gate</b>를 하나라도 실패하면 점수와 상관없이 회피 — <a href="#" data-go="gates">Risk Gate 보기</a></li>
    </ul></section>
  <section class="card"><h2>시장 국면 규칙</h2><div class="scroll"><table class="t"><thead><tr><th>국면</th><th class="l">조건</th><th class="l">가격·비중 조정</th></tr></thead><tbody>
    ${[['과열', 'c-r', '과열 신호 3개 이상, 공포보다 많음', ENG.regime({h1: 1, h2: 1, h3: 1}).txt], ['공포', 'c-g', '공포 신호 3개 이상, 과열보다 많음', ENG.regime({f1: 1, f2: 1, f3: 1}).txt], ['중립', 'c-y', '그 밖', ENG.regime({}).txt]].map(([n, c, w, t]) =>
      `<tr><td class="${c} bold">${n}</td><td class="l">${w}</td><td class="l" style="white-space:normal">${t}</td></tr>`).join('')}
  </tbody></table></div><span class="sub">지금 국면: <b>${esc(calc().regime.name)}</b> · 체크는 <a href="#" data-go="signal">통합 신호등</a>에서</span></section>
  <section class="card"><h2>종목 정성 플래그</h2><div class="row">${ENG.SFL.map(([, l, w]) => `<span class="pill ${w > 0 ? 'c-g' : 'c-r'}">${l} ${w > 0 ? '+' : ''}${w}</span>`).join('')}</div>
    <span class="sub">'경기민감 실적 정점'은 가격 계산 때 EPS를 BPS×15%의 정상 이익으로 바꿔 낮은 PER 함정을 피합니다.</span></section>
  <details class="card"><summary class="bold">켈리(소프식) 비중 계산식</summary>
    <ul class="sub" style="padding-left:18px"><li>f = 켈리 배수 × (p − (1−p)/b) · b = (매도가 − 진입가) ÷ (진입가 − 손절가) · p = 통합점수로 추정한 승률 (50점 45% ~ 100점 60%, 35~65%로 제한)</li>
    <li>f ≤ 0 이면 우위 없음(0%) · 종목당 상한 · 합계가 주식 상한을 넘으면 비율대로 축소 · 남는 비중은 현금</li>
    <li>승률·가중치·국면 조정 폭은 검증되지 않은 가정값입니다. 결과는 투자 권유가 아닙니다.</li></ul></details>`;
}

// ═══════════════ 종목 스크리닝 ═══════════════
function vScreen() {
  const I = invInit(), C = calc(), ch = S.v.charter;
  const all = C.results.filter((o) => S.mkt === 'all' || o.r.market === S.mkt);
  const pass = all.filter((o) => !o.grade.x).length;
  let list = all.filter((o) => (!I.onlyPass || !o.grade.x) && (I.src === 'all' || (I.src === 'csv' ? o.r.source === 'csv' : o.r.source !== 'csv')));
  const sorts = {score: (a, b) => (a.grade.x - b.grade.x) || b.grade.sc - a.grade.sc || b.fs - a.fs, fs: (a, b) => b.fs - a.fs, dy: (a, b) => (b.r.dy ?? -1) - (a.r.dy ?? -1), per: (a, b) => (a.r.per > 0 ? a.r.per : 1e9) - (b.r.per > 0 ? b.r.per : 1e9), name: (a, b) => a.r.n.localeCompare(b.r.n, 'ko')};
  list.sort(sorts[I.sort] || sorts.score);
  const picked = I.picks.map((n) => C.by[n]).filter(Boolean), full = picked.length >= 5;
  const secs = {}; picked.forEach((o) => { secs[o.r.s] = (secs[o.r.s] || 0) + 1; });
  const dup = Object.entries(secs).filter(([, c]) => c > 1).map(([k, c]) => `${k} ${c}개`);
  const mkc = {KR: picked.filter((o) => o.r.market === 'KR').length, US: picked.filter((o) => o.r.market === 'US').length};
  const avgDy = picked.length ? picked.reduce((a, o) => a + (o.r.dy || 0), 0) / picked.length : 0;
  const msg = picked.length < 3 ? `<span class="c-r">${3 - picked.length}개 더 골라야 해요 (3~5개).</span>`
    : `<span class="c-g">선택 완료 · 평균 배당수익률 ${avgDy.toFixed(1)}% · 국내 ${mkc.KR} · 해외 ${mkc.US}${dup.length ? '</span> · <span class="c-y">업종 겹침: ' + esc(dup.join(', ')) : ' · 업종 분산 양호'}</span>`;
  const verdict = (o) => (o.grade.x ? '<span class="pill c-r">제외</span>' : o.grade.sc >= 13 ? '<span class="pill c-g">매수 후보</span>' : '<span class="pill c-m">관찰</span>');
  const plan = picked.map((o) => { const r = o.r, z = ENG.band(r), fp = C.fps[r.n], cur = r.cur;
    if (!z) return `<tr><td>${esc(r.n)}</td><td colspan="7" class="l c-m">PER·PBR·현재가가 없어 매수 구간을 계산할 수 없어요</td></tr>`;
    const pos = !z.ok ? ['구간 없음', 'c-m'] : r.px < z.lo ? ['구간 아래', 'c-m'] : r.px <= z.hi ? ['매수 구간 안', 'c-g'] : ['구간 위 · 대기', 'c-r'];
    const mx = Math.max(z.sell, r.px) * 1.05, L = z.ok ? z.lo / mx * 100 : 0, Wd = z.ok ? (z.hi - z.lo) / mx * 100 : 0, P = r.px / mx * 100;
    const held = S.v.meta?.state?.holdings?.[r.n]?.avg;
    return `<tr><td>${esc(r.n)} ${mkTag(r.market)}</td><td>${fmtPx(r.px, cur)}</td>
      <td class="l">${z.ok ? fmtPx(z.lo, cur) + ' ~ ' + fmtPx(z.hi, cur) : '<span class="c-m">지표가 동시에 맞지 않음</span>'}
        <div style="position:relative;height:6px;border-radius:9px;background:var(--pn2);margin-top:4px;min-width:140px"><i style="position:absolute;top:0;bottom:0;left:${L}%;width:${Wd}%;background:var(--g);opacity:.6;border-radius:9px"></i><b style="position:absolute;top:-3px;left:${P}%;width:3px;height:12px;background:var(--ink)"></b></div></td>
      <td class="l ${pos[1]}">${pos[0]}</td>
      <td>${held ? `<span class="c-m" title="보유 평균가가 우선">${fmtPx(held, cur)} (보유)</span>` : `<input class="num" inputmode="decimal" data-mybuy="${esc(r.n)}" value="${esc(I.myBuys[r.n] ?? '')}" placeholder="${fmtPx(Math.min(o.p?.b ?? r.px, r.px), cur)}" aria-label="${esc(r.n)} 내 매수가">`}</td>
      <td class="c-r bold">${fp ? fmtPx(fp.l, cur) : '-'}</td><td>${fmtPx(z.sell, cur)}</td><td class="${cls(o.color)} bold">${esc(o.signal)}</td></tr>`; }).join('');
  return header(`종목 스크리닝 · 후보 ${all.length}개 중 ${pass}개 통과`, '관심종목 + CSV 후보 → 기준표 통과 → 3~5개 선택', mkFilter()) + saveBar() + `
  <section class="card"><div class="row between"><h2>최종 선택 <span class="sub">${picked.length}/5</span></h2><button class="btn" data-act="autoPick">통합 점수 상위로 자동 선택</button></div>
    <div class="grid" style="grid-template-columns:repeat(auto-fit,minmax(150px,1fr))">
      ${[0, 1, 2, 3, 4].map((i) => { const o = picked[i]; return o ? `<div class="card" style="border-color:var(--g);padding:12px"><span class="sub">${mkTag(o.r.market)} ${esc(o.r.s)}</span><b>${esc(o.r.n)}</b>
        <span><b class="c-g" style="font-size:20px">${o.grade.sc}</b><span class="sub">/14 · 통합 ${o.fs}점 · 배당 ${o.r.dy ?? '-'}%</span></span></div>`
        : `<div class="card" style="border-style:dashed;place-items:center;display:grid;min-height:92px;color:var(--mu);font-size:13px">${i < 3 ? '필수 슬롯' : '선택 슬롯'}</div>`; }).join('')}
    </div><p style="margin:0;font-size:14px">${msg}</p></section>
  <section class="card"><h2>가격 계획 · 내 기준으로 계산한 가격대</h2>
    <div class="row"><label class="row" style="gap:8px">배당·가치 방법론 손절 <input class="num" style="width:80px" type="number" min="1" max="50" step="1" data-inv="stop" value="${I.settings.stop_pct}" aria-label="손절 %"> % 하락</label>
      <span class="sub">손절가 칸은 투자원칙(−${ch.stop_pct}%)까지 반영한 최종값</span></div>
    <div class="scroll"><table class="t" style="min-width:860px"><thead><tr><th>종목</th><th>현재가</th><th class="l">매수 구간</th><th class="l">위치</th><th>내 매수가</th><th>손절가</th><th>매도 검토가</th><th>신호</th></tr></thead><tbody>
      ${plan || '<tr><td colspan="8" class="l c-m">아래 표에서 종목을 고르면 가격 계획이 나와요</td></tr>'}</tbody></table></div>
    <ul class="sub" style="margin:0;padding-left:18px"><li>매수 구간 · 배당수익률 3~5%, PER 10~15배, PBR 0.6~1.2배를 동시에 만족하는 주가 범위 (주당배당금·EPS·BPS로 역산)</li>
      <li>매도 검토가 · PER 20배 또는 PBR 1.8배에 먼저 닿는 주가 · 내 매수가를 넣으면 손절가가 그 가격 기준으로 바뀝니다</li>
      <li>배당 삭감이나 영업이익률 5% 미만 공시가 나오면 가격과 상관없이 재검토</li></ul></section>
  <div class="row">
    <label class="chk"><input type="checkbox" data-inv="onlyPass" ${I.onlyPass ? 'checked' : ''}>통과 종목만</label>
    <label class="row" style="gap:6px">정렬 <select class="txt" style="width:auto" data-inv="sort">${[['score', '기준표 점수'], ['fs', '통합 점수'], ['dy', '배당수익률 높은 순'], ['per', 'PER 낮은 순'], ['name', '이름 순']].map(([k, l]) => `<option value="${k}" ${I.sort === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
    <label class="row" style="gap:6px">출처 <select class="txt" style="width:auto" data-inv="src">${[['all', '전체'], ['watch', '관심종목'], ['csv', 'CSV 후보']].map(([k, l]) => `<option value="${k}" ${I.src === k ? 'selected' : ''}>${l}</option>`).join('')}</select></label>
  </div>
  <section class="card"><div class="scroll"><table class="t" style="min-width:980px"><thead><tr><th>선택</th><th>종목</th>${ENG.RULES.map((x) => `<th>${x.l.replace('연속 증배 연수', '연속 증배')}</th>`).join('')}<th>점수</th><th>통합</th><th class="l">판정</th><th></th></tr></thead><tbody>
    ${list.map((o) => { const r = o.r, on = I.picks.includes(r.n), dis = o.grade.x || (full && !on);
      return `<tr style="${o.grade.x ? 'opacity:.55' : on ? 'background:#13261C' : ''}"><td><input type="checkbox" data-pick="${esc(r.n)}" ${on ? 'checked' : ''} ${dis ? 'disabled' : ''} aria-label="${esc(r.n)} 선택" style="width:20px;height:20px;accent-color:var(--ac)"></td>
      <td>${esc(r.n)} ${mkTag(r.market)} ${srcTag(r)}<div class="c-m" style="font-size:12px">${esc(r.s)}</div></td>
      ${ENG.RULES.map((x, i) => `<td class="${['c-r bold', 'c-m', 'c-g bold'][o.grade.g[i]]}">${esc(fmtV(r, x))}</td>`).join('')}
      <td class="bold">${o.grade.sc}<span class="c-m">/14</span></td><td>${o.fs}</td><td class="l">${verdict(o)}</td>
      <td>${r.source === 'csv' ? (r.code ? `<button class="btn sm" data-act="addWatch" data-n="${esc(r.n)}">관심종목 추가</button>` : '<span class="c-m" style="font-size:11px">코드 없음</span>') + ` <button class="btn sm" data-act="rmCand" data-n="${esc(r.n)}" aria-label="${esc(r.n)} 후보 빼기">빼기</button>` : ''}</td></tr>`; }).join('')}
  </tbody></table></div>
  <span class="sub">관심종목은 NAS가 실시세·재무로 매일 계산합니다. CSV 후보는 붙여넣은 수치 그대로 계산하며, 종목코드가 있으면 '관심종목 추가'로 실데이터 수집 대상에 넣을 수 있습니다.</span></section>
  <details class="card" ${I.candidates.length ? '' : 'open'}><summary class="bold">CSV 후보 붙여넣기 (Claude에게 추천받기)</summary>
    <p class="sub">1) 요청문을 복사해 Claude에게 보내면 같은 형식의 CSV로 후보를 받을 수 있어요. 2) 받은 CSV를 붙여넣고 적용하세요.<br>형식: ${esc(CSV_HEAD)}</p>
    <div class="row"><button class="btn" data-act="copyPrompt">추천 요청문 복사</button><span class="sub" id="copied" aria-live="polite"></span></div>
    <textarea id="csvBox" class="txt" style="min-height:150px;padding:10px;font-family:ui-monospace,Menlo,monospace;font-size:14px" aria-label="CSV 붙여넣기" placeholder="한빛통신,통신,4.2,45,0.9,12,55,12,6,N,32000,31000,29500,18,56,576,KR,000000"></textarea>
    <div class="row"><button class="btn pri" data-act="csvApply">적용</button><button class="btn" data-act="csvAdd">기존 후보에 더하기</button><button class="btn" data-act="csvSample">예시 후보 20개 (가상)</button><button class="btn" data-act="csvClear">CSV 후보 비우기</button>
      <span class="sub" aria-live="polite">${esc(I.csvMsg)}</span></div></details>
  <p class="sub">예시 후보는 가상의 종목과 수치입니다. 투자 판단은 실제 공시 수치로 직접 확인하세요. 투자 권유가 아닙니다.</p>`;
}

// ═══════════════ 통합 신호등 ═══════════════
function vSignal() {
  const I = invInit(), C = calc(), v = S.v, ch = v.charter, W = ENG.normW(I.settings.weights), reg = C.regime, st = I.settings;
  const hold = v.meta?.state?.holdings || {};
  const inMk = (o) => S.mkt === 'all' || o.r.market === S.mkt;
  const li = (arr, f) => arr.map((o) => `<li>${esc(o.r.n)} ${mkTag(o.r.market)} <span class="c-m" style="float:right">${o[f]}점</span></li>`).join('') || '<li class="c-m">없음</li>';
  const AL = Object.fromEntries(C.alloc.items.map((i) => [i.n, i]));
  const finalNames = new Set(C.top.final.map((o) => o.r.n));
  const heldOnly = C.results.filter((o) => hold[o.r.n]?.qty > 0 && !finalNames.has(o.r.n));
  const lamp = (c, l, val, cur, on) => `<div class="lamp ${on ? 'on ' + cls(c) : ''}"><i style="background:${{g: 'var(--g)', y: 'var(--y)', r: 'var(--r)'}[c]}"></i>${l}${on ? ' · 켜짐' : ''}<b>${val == null ? '-' : fmtPx(val, cur)}</b></div>`;
  const card = (o, inFinal) => { const r = o.r, p = o.p, fp = C.fps[r.n], cur = r.cur; if (!fp) return `<article class="card"><h2>${esc(r.n)}</h2><p class="sub">가격 데이터가 없어요</p></article>`;
    const [c, t] = sigOf(r.px, fp), e0 = Math.min(fp.b, r.px), a = AL[r.n];
    return `<article class="card" style="border:${c ? '2px solid ' + {g: 'var(--g)', y: 'var(--y)', r: 'var(--r)'}[c] : '1px solid var(--ln)'}">
      <div class="row between"><h2>${esc(r.n)} ${mkTag(r.market)} ${srcTag(r)}</h2><span class="sub">${fmtPx(r.px, cur)}</span></div>
      ${lamp('g', '매수가', fp.b, cur, c === 'g')}${lamp('y', '매도가', fp.s, cur, c === 'y')}${lamp('r', '손절가', fp.l, cur, c === 'r')}
      ${reg.split && c === 'g' ? `<span class="sub">분할 매수: ${fmtPx(e0, cur)} · ${fmtPx(e0 * 0.9, cur)} · ${fmtPx(e0 * 0.8, cur)} (각 1/3)</span>` : ''}
      <b class="${cls(c)}">● ${esc(t)}${o.overheated ? ' · <span class="c-r">RSI 과열</span>' : ''}</b>
      ${inFinal && a ? `<span style="font-size:13px">켈리 비중 <b style="color:var(--ac);font-size:16px">${Math.round(a.f * 100)}%</b>${a.b ? ` · 손익비 ${a.b.toFixed(1)} · 승률 ${Math.round(a.pw * 100)}%` : ''}${a.why ? ' · ' + esc(a.why) : ''}${a.capped ? ' · 상한 적용' : ''}${a.scaled ? ` · 주식 합계 ${Math.round(C.alloc.eq_cap * 100)}%로 축소` : ''}${reg.km < 1 ? ' · 과열 ×0.5' : ''}</span>` : '<span class="sub">보유 종목 · 통합 포트폴리오 밖</span>'}
      <span class="sub" style="font-size:12px">${fp.held ? '손절 기준 = 평균 매수가 · ' : C.own[r.n] ? '손절 기준 = 내 매수가 · ' : ''}통합 ${o.fs}점 = 배당·가치 ${o.ms}×${Math.round(W.m * 100)}% + 퀀트 ${o.qs}×${Math.round(W.q * 100)}% + 버핏 ${o.bs}×${Math.round(W.b * 100)}% + 정성 ${o.ss}×${Math.round(W.s * 100)}% · ROE ${o.roe.toFixed(1)}%</span>
      ${p ? `<div class="scroll"><table class="t" style="font-size:12px"><thead><tr><th></th><th>매수</th><th>매도</th><th>손절</th></tr></thead><tbody>
        ${[['배당·가치', p.M], ['퀀트·차트', p.Q], ['버핏', p.B]].map(([n, x]) => (x ? `<tr><td class="c-m">${n}</td><td>${fmtPx(x.b, cur)}</td><td>${fmtPx(x.s, cur)}</td><td>${fmtPx(x.l, cur)}</td></tr>` : '')).join('')}
        <tr><td class="c-m">가중평균</td><td>${fmtPx(p.b, cur)}</td><td>${fmtPx(p.s, cur)}</td><td>${fmtPx(p.l, cur)}</td></tr>
        <tr><td class="bold">최종 (투자원칙)</td><td class="c-g bold">${fmtPx(fp.b, cur)}</td><td class="c-y bold">${fmtPx(fp.s, cur)}</td><td class="c-r bold">${fmtPx(fp.l, cur)}</td></tr></tbody></table></div>` : ''}
    </article>`; };
  const finals = C.top.final.filter(inMk);
  const qbox = (arr, title, cl) => `<fieldset style="flex:1 1 300px;border:1px solid var(--ln);border-radius:12px;padding:10px 12px;margin:0"><legend class="${cl} bold">${title}</legend>${arr.map(([k, l]) => `<label class="chk"><input type="checkbox" data-qmk="${k}" ${I.qual.market[k] ? 'checked' : ''}>${l}</label>`).join('')}</fieldset>`;
  const flagRows = C.results.filter((o) => !o.grade.x && inMk(o)).sort((a, b) => b.fs - a.fs);
  return header('통합 신호등', '배당·가치 + 퀀트·차트 + 버핏 + 정성 점검 가중평균 · 소프식 켈리 비중 · 투자원칙 반영', mkFilter()) + saveBar() + `
  <section class="card"><div class="row" style="align-items:flex-start;gap:20px">
    <div style="flex:2 1 320px;display:flex;flex-direction:column;gap:6px">${[['m', '배당·가치'], ['q', '퀀트·차트·소프'], ['b', '버핏 가치투자'], ['s', '정성 점검']].map(([k, l]) =>
      `<label style="display:grid;grid-template-columns:110px minmax(0,1fr) 48px;gap:10px;align-items:center;font-size:14px">${l}<input type="range" min="0" max="10" step="1" value="${st.weights[k]}" data-w="${k}" style="accent-color:var(--ac);min-height:36px"><b style="text-align:right" id="wl-${k}">${Math.round(W[k] * 100)}%</b></label>`).join('')}</div>
    <div style="display:flex;flex-direction:column;gap:6px"><span class="sub">켈리 배수</span><div class="seg">${[[0.25, '¼'], [0.5, '½'], [1, '1']].map(([k, l]) => `<button class="${st.kelly_fraction === k ? 'on' : ''}" data-kf="${k}" aria-pressed="${st.kelly_fraction === k}">${l}</button>`).join('')}</div></div>
    <div style="display:flex;flex-direction:column;gap:6px"><label class="sub" for="capIn">종목당 최대 % (투자원칙 ≤ ${ch.max_weight_pct})</label><input id="capIn" class="num" style="width:90px" type="number" min="5" max="${ch.max_weight_pct}" step="1" data-inv="cap" value="${st.cap_pct}"></div>
    <div style="display:flex;flex-direction:column;gap:6px"><span class="sub">종목 수</span><div class="seg">${[3, 4, 5].map((n) => `<button class="${st.n_pick === n ? 'on' : ''}" data-np="${n}" aria-pressed="${st.n_pick === n}">${n}</button>`).join('')}</div></div>
    <div style="display:flex;flex-direction:column;gap:6px"><span class="sub">&nbsp;</span><button class="btn" data-act="invDefaults">기본값</button></div>
  </div></section>
  <section class="card"><h2>정성 점검 · 시장 국면 <span class="sub">체크한 신호로 국면을 판정해 가격·비중에 반영</span></h2>
    <div class="row" style="align-items:flex-start;gap:12px">${qbox(ENG.HEAT, '과열 신호', 'c-r')}${qbox(ENG.FEAR, '공포 신호', 'c-g')}</div>
    <div class="banner" style="border:2px solid ${reg.k === 'heat' ? 'var(--r)' : reg.k === 'fear' ? 'var(--g)' : 'var(--y)'}"><span><span class="sub">현재 국면</span><br><b style="font-size:20px">${reg.name}</b> <span class="sub">과열 ${reg.h} · 공포 ${reg.f}</span></span><span style="flex:1 1 260px;font-size:13px">${esc(reg.txt)}</span></div>
    <div class="row"><button class="btn" data-act="qlNow">2026년 12월 상황 불러오기</button><button class="btn" data-act="qlReset">체크 모두 해제</button></div></section>
  <section class="card"><h2>종목별 정성 플래그 <span class="sub">기본 50점에서 가감, 통합점수에 '정성 점검' 비중만큼 반영</span></h2>
    <div class="scroll"><table class="t" style="min-width:760px"><thead><tr><th>종목</th>${ENG.SFL.map(([, l, w]) => `<th style="text-align:center">${l}<div class="c-m" style="font-size:11px">${w > 0 ? '+' : ''}${w}</div></th>`).join('')}<th>정성 점수</th></tr></thead><tbody>
    ${flagRows.map((o) => `<tr><td>${esc(o.r.n)} ${mkTag(o.r.market)}<div class="c-m" style="font-size:12px">${esc(o.r.s)}</div></td>${ENG.SFL.map(([k, l]) => `<td style="text-align:center"><input type="checkbox" data-qf="${esc(o.r.n)}" data-k="${k}" ${(I.qual.stocks[o.r.n] || {})[k] ? 'checked' : ''} aria-label="${esc(o.r.n)} ${l}" style="width:20px;height:20px;accent-color:var(--ac)"></td>`).join('')}<td class="bold">${o.ss}</td></tr>`).join('')}
    </tbody></table></div></section>
  <section class="grid" style="grid-template-columns:repeat(auto-fit,minmax(220px,1fr))">
    <div class="card"><h2>배당·가치 TOP</h2><ol style="margin:0;padding-left:20px">${li(C.top.m, 'ms')}</ol></div>
    <div class="card"><h2>퀀트·차트 TOP</h2><ol style="margin:0;padding-left:20px">${li(C.top.q, 'qs')}</ol></div>
    <div class="card"><h2>버핏 가치 TOP</h2><ol style="margin:0;padding-left:20px">${li(C.top.b, 'bs')}</ol></div>
    <div class="card" style="border-color:var(--ac)"><h2>통합 포트폴리오</h2><ol style="margin:0;padding-left:20px">${li(C.top.final, 'fs')}</ol></div>
  </section>
  <h2 class="grp">통합 포트폴리오 신호 <span class="sub">${finals.length}종목${S.mkt !== 'all' ? ' · ' + (S.mkt === 'KR' ? '국내' : '해외') + '만' : ''}</span></h2>
  <section class="grid" style="grid-template-columns:repeat(auto-fill,minmax(290px,1fr))">${finals.map((o) => card(o, true)).join('') || '<p class="sub">해당 종목 없음</p>'}</section>
  ${heldOnly.filter(inMk).length ? `<h2 class="grp">보유 종목 (통합 포트폴리오 밖) <span class="sub">매도·축소 검토 대상</span></h2><section class="grid" style="grid-template-columns:repeat(auto-fill,minmax(290px,1fr))">${heldOnly.filter(inMk).map((o) => card(o, false)).join('')}</section>` : ''}
  <section class="card"><div class="row between"><h2>소프식 비중 · ${st.kelly_fraction === 0.5 ? '하프' : st.kelly_fraction === 0.25 ? '¼' : '풀'} 켈리 <span class="sub">주식 ${Math.round(C.alloc.equity * 100)}% · 현금 ${Math.round(C.alloc.cash * 100)}% · 주식 상한 ${Math.round(C.alloc.eq_cap * 100)}%</span></h2>
      <button class="btn pri" data-act="toTargets" ${S.demo ? 'title="예시 모드에서는 저장되지 않습니다"' : ''}>리밸런싱 목표로 보내기</button></div>
    ${C.alloc.items.map((a) => `<div style="display:grid;grid-template-columns:9em minmax(0,1fr) 3.5em;gap:8px;align-items:center;font-size:13px;margin:4px 0"><span>${esc(a.n)}</span><div style="height:9px;background:var(--pn2);border-radius:9px;overflow:hidden"><i style="display:block;height:100%;width:${a.f * 100}%;background:var(--ac)"></i></div><span>${Math.round(a.f * 100)}%</span></div>`).join('')}
    <div style="display:grid;grid-template-columns:9em minmax(0,1fr) 3.5em;gap:8px;align-items:center;font-size:13px;margin:4px 0"><span>현금</span><div style="height:9px;background:var(--pn2);border-radius:9px;overflow:hidden"><i style="display:block;height:100%;width:${C.alloc.cash * 100}%;background:var(--mu)"></i></div><span>${Math.round(C.alloc.cash * 100)}%</span></div>
    <span class="sub">‘리밸런싱 목표로 보내기’는 이 비중을 목표 비중(관심종목만, 소수 첫째 자리)으로 저장하고 나머지 종목의 목표는 0으로, 현금은 나머지로 둡니다. 주문은 주문표를 보고 직접 냅니다.</span></section>
  <section class="card"><h2>후보 ${C.results.filter(inMk).length}개 신호</h2><div class="scroll"><table class="t" style="min-width:760px"><thead><tr><th class="l">신호</th><th>종목</th><th>현재가</th><th>매수가</th><th>매도가</th><th>손절가</th><th>통합점수</th></tr></thead><tbody>
    ${[...C.results].filter(inMk).sort((a, b) => b.fs - a.fs).map((o) => { const fp = C.fps[o.r.n], [c, t] = fp ? sigOf(o.r.px, fp) : ['', '계산 불가'];
      return `<tr style="${o.grade.x ? 'opacity:.55' : ''}"><td class="l ${o.grade.x ? 'c-m' : cls(c) + ' bold'}">● ${o.grade.x ? '제외' : esc(t)}</td><td>${esc(o.r.n)} ${mkTag(o.r.market)} ${srcTag(o.r)}</td><td>${fmtPx(o.r.px, o.r.cur)}</td>
        <td class="c-g">${fp ? fmtPx(fp.b, o.r.cur) : '-'}</td><td class="c-y">${fp ? fmtPx(fp.s, o.r.cur) : '-'}</td><td class="c-r">${fp ? fmtPx(fp.l, o.r.cur) : '-'}</td><td class="bold">${o.fs}</td></tr>`; }).join('')}
  </tbody></table></div><span class="sub">손절가는 투자원칙(−${ch.stop_pct}%)까지 반영한 최종값입니다. 정한 규칙의 계산 결과이며 투자 권유가 아닙니다.</span></section>`;
}

// ── 투자 화면 이벤트 ──
function invRerender(keepScroll = true) { const y = window.scrollY; render(); if (keepScroll) window.scrollTo(0, y); }
async function invAct(name, el) {
  const I = invInit();
  switch (name) {
    case 'invSave': return invSave();
    case 'invUndo': invInit(true); return invRerender();
    case 'invDefaults': I.settings = {weights: {m: 5, q: 5, b: 5, s: 3}, kelly_fraction: 0.5, cap_pct: S.v.charter.max_weight_pct, n_pick: 5, stop_pct: 10}; markDirty(); return invRerender();
    case 'autoPick': { const C = calc(); I.picks = C.top.final.slice(0, 5).map((o) => o.r.n); markDirty(); return invRerender(); }
    case 'qlNow': I.qual.market = {...ENG.NOW}; markDirty(); return invRerender();
    case 'qlReset': I.qual = {market: {}, stocks: {}}; markDirty(); return invRerender();
    case 'copyPrompt': try { await navigator.clipboard.writeText(PROMPT); $('#copied').textContent = '복사했어요.'; } catch (e) { $('#csvBox').value = PROMPT; $('#copied').textContent = '복사가 막혀 아래 칸에 넣어뒀어요. 직접 복사해 주세요.'; } return;
    case 'csvApply': case 'csvAdd': { const rows = parseCSV($('#csvBox').value);
      if (!rows.length) { I.csvMsg = '읽을 수 있는 행이 없어요. 형식을 확인해 주세요.'; return invRerender(); }
      const base = name === 'csvAdd' ? I.candidates : [], seen = new Set(base.map((c) => c.n));
      I.candidates = [...base, ...rows.filter((r) => !seen.has(r.n))].slice(0, 60); I.csvMsg = `${rows.length}개 후보를 ${name === 'csvAdd' ? '더했어요' : '적용했어요'}.`; markDirty(); return invRerender(); }
    case 'csvSample': I.candidates = parseCSV(SAMPLE20); I.csvMsg = '가상 예시 후보 20개를 넣었어요.'; markDirty(); return invRerender();
    case 'csvClear': I.candidates = []; I.picks = I.picks.filter((n) => S.v.universe.some((r) => r.n === n && r.source !== 'csv')); I.csvMsg = 'CSV 후보를 비웠어요.'; markDirty(); return invRerender();
    case 'rmCand': I.candidates = I.candidates.filter((c) => c.n !== el.dataset.n); I.picks = I.picks.filter((n) => n !== el.dataset.n); markDirty(); return invRerender();
    case 'addWatch': { const c = I.candidates.find((x) => x.n === el.dataset.n); if (!c) return;
      const r = await api('/api/v3/watchlist', {method: 'POST', body: JSON.stringify({name: c.n, code: c.code, market: c.market || 'KR', sector: c.s || ''})});
      toast(r.detail); I.candidates = I.candidates.filter((x) => x.n !== c.n); return invSave(); }
    case 'toTargets': { const C = calc(), names = new Set(S.v.meta?.names || []), targets = {}, skipped = [];
      for (const n of Object.keys(S.v.meta?.state?.targets || {})) if (n !== '현금') targets[n] = 0;
      for (const a of C.alloc.items) { if (!names.has(a.n)) { if (a.f > 0) skipped.push(a.n); continue; } targets[a.n] = Math.round(a.f * 1000) / 10; }
      const sum = Object.values(targets).reduce((x, y) => x + y, 0); targets['현금'] = Math.round((100 - sum) * 10) / 10;
      const v = await api('/api/v3/state', {method: 'PUT', body: JSON.stringify({targets})}); S.v = v; S.edit = null;
      toast(`목표 비중을 저장했어요${skipped.length ? ' · 관심종목이 아니라 뺀 종목: ' + skipped.join(', ') : ''}`); return go('rebalance'); }
  }
}
function invInput(t) {
  const I = invInit();
  if (t.dataset.w) { I.settings.weights[t.dataset.w] = Number(t.value); if (!Object.values(I.settings.weights).some((x) => x > 0)) I.settings.weights[t.dataset.w] = 1; markDirty(); const W = ENG.normW(I.settings.weights); for (const k of 'mqbs') { const el = document.getElementById('wl-' + k); if (el) el.textContent = Math.round(W[k] * 100) + '%'; } clearTimeout(invInput.h); invInput.h = setTimeout(() => invRerender(), 250); return true; }
  return false;
}
function invChange(t) {
  const I = invInit();
  if (t.dataset.pick) { const n = t.dataset.pick; I.picks = t.checked ? [...I.picks, n].slice(0, 5) : I.picks.filter((x) => x !== n); markDirty(); invRerender(); return true; }
  if (t.dataset.qmk) { if (t.checked) I.qual.market[t.dataset.qmk] = true; else delete I.qual.market[t.dataset.qmk]; markDirty(); invRerender(); return true; }
  if (t.dataset.qf) { const f = I.qual.stocks[t.dataset.qf] || (I.qual.stocks[t.dataset.qf] = {}); if (t.checked) f[t.dataset.k] = true; else delete f[t.dataset.k]; markDirty(); invRerender(); return true; }
  if (t.dataset.mybuy) { const v = Number(t.value); if (v > 0) I.myBuys[t.dataset.mybuy] = v; else delete I.myBuys[t.dataset.mybuy]; markDirty(); invRerender(); return true; }
  if (t.dataset.inv === 'stop') { const v = Number(t.value); if (v >= 1 && v <= 50) { I.settings.stop_pct = v; markDirty(); } invRerender(); return true; }
  if (t.dataset.inv === 'cap') { const v = Math.min(S.v.charter.max_weight_pct, Math.max(5, Number(t.value) || 0)); I.settings.cap_pct = v; markDirty(); invRerender(); return true; }
  if (t.dataset.inv === 'onlyPass') { I.onlyPass = t.checked; invRerender(); return true; }
  if (t.dataset.inv === 'sort') { I.sort = t.value; invRerender(); return true; }
  if (t.dataset.inv === 'src') { I.src = t.value; invRerender(); return true; }
  return false;
}
function invClick(t) {
  const I = invInit();
  if (t.dataset.kf) { I.settings.kelly_fraction = Number(t.dataset.kf); markDirty(); invRerender(); return true; }
  if (t.dataset.np) { I.settings.n_pick = Number(t.dataset.np); markDirty(); invRerender(); return true; }
  return false;
}

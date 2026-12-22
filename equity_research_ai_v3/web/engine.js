// EQUITY RESEARCH AI v3 — 투자 방법론 계산 엔진 (브라우저용)
// methodology.py · charter.py(final_prices, allocation) 와 같은 계산. tests/test_engine_parity.py 로 결과 일치를 확인한다.
// 웹앱의 종목 스크리닝·통합 신호등에서 가중치·켈리·종목 수를 바꿀 때 서버를 거치지 않고 즉시 다시 계산하는 데 쓴다.
const ENG = (() => {
  const RULES = [
    {k: 'dy', l: '배당수익률', u: '%', b: '3~5%', a: '7% 이상', buy: (v) => v >= 3 && v <= 5, av: (v) => v >= 7},
    {k: 'po', l: '배당성향', u: '%', b: '30~50%', a: '70% 이상', buy: (v) => v >= 30 && v <= 50, av: (v) => v >= 70},
    {k: 'pbr', l: 'PBR', u: '배', b: '0.6~1.2배', a: '1.8배 이상', buy: (v) => v >= 0.6 && v <= 1.2, av: (v) => v >= 1.8},
    {k: 'per', l: 'PER', u: '배', b: '10~15배', a: '5배 이하 · 20배 초과', buy: (v) => v >= 10 && v <= 15, av: (v) => v <= 5 || v > 20},
    {k: 'eq', l: '자기자본비율', u: '%', b: '50% 이상', a: '20% 이하', buy: (v) => v >= 50, av: (v) => v <= 20},
    {k: 'opm', l: '영업이익률', u: '%', b: '10% 이상', a: '5% 미만', buy: (v) => v >= 10, av: (v) => v < 5},
    {k: 'yr', l: '연속 증배 연수', u: '년', b: '3년 이상', a: '배당 삭감 있음', buy: (v, r) => v >= 3 && !r.cut, av: (v, r) => !!r.cut},
  ];
  const HEAT = [['h1', '상위 1~2개 업종이 시총·거래대금의 30~50% 이상'], ['h2', '사상 최대 실적에도 주가 하락(호재 둔감)'], ['h3', '레버리지 ETF·신용잔고 급증, 하루 변동폭 확대'], ['h4', '덜 오른 관련주로 순환매 확산'], ['h5', '증권사 전망 상단·외국계 목표치 줄상향'], ['h6', '첫 목표주가 하향 리포트 등장'], ['h7', '중앙은행 금리 인상 시작'], ['h8', '테마·찌라시 급등주 속출']];
  const FEAR = [['f1', '지수·주도주 고점 대비 −40% 이상'], ['f2', '목표주가 일제 하향, 극단적 비관 리포트'], ['f3', '개인 이탈·예탁금 급감'], ['f4', '연간 전망이 보수적으로 수렴(3포 전망)'], ['f5', '주도주 PBR이 과거 저점(약 1배) 근처'], ['f6', '이익 추정치는 상향 중(실적·주가 괴리)'], ['f7', '자사주·주주환원·증안펀드 등 수급 지지']];
  const SFL = [['lead', '주도 업종 대장주', -10], ['theme', '테마·찌라시', -20], ['peak', '경기민감 실적 정점', -10], ['tpcut', '목표가 하향 시작', -5], ['ret', '주주환원 확대', 10], ['est', '이익 추정 상향', 10]];
  const NOW = {f1: true, f2: true, f3: true, f6: true, f7: true, h6: true, h7: true};

  const num = (v) => { if (v === null || v === undefined || v === '' || typeof v === 'boolean') return null; const f = Number(v); return Number.isFinite(f) ? f : null; };
  const jround = (x) => Math.floor(x + 0.5);
  const tick = (p, cur) => cur !== 'KRW' ? 0.01 : p < 2000 ? 1 : p < 5000 ? 5 : p < 20000 ? 10 : p < 50000 ? 50 : p < 200000 ? 100 : p < 500000 ? 500 : 1000;
  const roundPrice = (p, cur) => { if (p == null || !(p > 0)) return null; const t = tick(p, cur), v = jround(p / t) * t; return cur !== 'KRW' ? Math.round(v * 100) / 100 : Math.trunc(v); };
  const ceilPrice = (p, cur) => { if (cur !== 'KRW') return Math.ceil(Math.round(p * 100 * 1e6) / 1e6) / 100; const t = tick(p, cur); return Math.trunc(Math.ceil(Math.round(p / t * 1e6) / 1e6) * t); };

  function grade(r) {
    const g = [], missing = [];
    for (const x of RULES) { const v = num(r[x.k]); if (v === null) { g.push(1); missing.push(x.k); continue; } g.push(x.av(v, r) ? 0 : x.buy(v, r) ? 2 : 1); }
    return {g, sc: g.reduce((a, b) => a + b, 0), x: g.includes(0), missing};
  }
  function band(r) {
    const px = num(r.px), per = num(r.per), pbr = num(r.pbr), dy = num(r.dy) || 0;
    if (!px || !per || !pbr) return null;
    const eps = px / per, bps = px / pbr, dps = px * dy / 100;
    const lo = Math.max(dps / 0.05, eps * 10, bps * 0.6), hi = Math.min(dps > 0 ? dps / 0.03 : 0, eps * 15, bps * 1.2), sell = Math.min(eps * 20, bps * 1.8);
    return {lo, hi, sell, ok: hi > lo};
  }
  function pctRank(values, hi) { const srt = [...values].sort((a, b) => a - b), n = (values.length - 1) || 1; return values.map((v) => { const i = srt.indexOf(v); return hi ? i / n : 1 - i / n; }); }
  function quantScores(rows) {
    if (!rows.length) return [];
    const f = (r, k, d = 0) => (num(r[k]) !== null ? num(r[k]) : d);
    const pe = pctRank(rows.map((r) => (f(r, 'per') > 0 ? f(r, 'per') : 1e9))), pb = pctRank(rows.map((r) => f(r, 'pbr', 1e9)));
    const op = pctRank(rows.map((r) => f(r, 'opm', -1e9)), true), eq = pctRank(rows.map((r) => f(r, 'eq', -1e9)), true), mo = pctRank(rows.map((r) => f(r, 'ret', -1e9)), true);
    return rows.map((r, i) => { const px = f(r, 'px'), m60 = f(r, 'm60'), m120 = f(r, 'm120');
      const tr = (m120 && px > m120 ? 0.5 : 0) + (m60 && m120 && m60 > m120 ? 0.5 : 0);
      return jround(100 * (0.3 * (pe[i] + pb[i]) / 2 + 0.25 * (op[i] + eq[i]) / 2 + 0.25 * mo[i] + 0.2 * tr)); });
  }
  function regime(mk) {
    mk = mk || {};
    const h = HEAT.filter(([k]) => mk[k]).length, f = FEAR.filter(([k]) => mk[k]).length;
    if (h >= 3 && h > f) return {k: 'heat', name: '과열', h, f, km: 0.5, eq: 0.6, bm: 0.95, sm: 0.92, pm: 0.7, split: false, txt: '켈리 ×0.5 · 주식 비중 최대 60% · 매수가 5% 낮춤 · 매도가 8% 낮춰 일찍 익절 · 손절폭 30% 좁힘'};
    if (f >= 3 && f > h) return {k: 'fear', name: '공포', h, f, km: 1, eq: 1.0, bm: 1.03, sm: 1, pm: 1, split: true, txt: '매수가 3% 높여 3회 분할 진입(현재가·−10%·−20%) · 손절가는 마지막 분할가 기준 · 주식 비중 상한 없음'};
    return {k: 'mid', name: '중립', h, f, km: 1, eq: 0.85, bm: 1, sm: 1, pm: 1, split: false, txt: '기본 규칙 · 주식 비중 최대 85%'};
  }
  function adjustPeak(r, fl) { const px = num(r.px), pbr = num(r.pbr); if (!fl.peak || !pbr || pbr <= 0 || !px) return r; const epsN = px / pbr * 0.15; return {...r, per: px / epsN}; }
  const qualScore = (fl) => Math.max(0, Math.min(100, 50 + 2 * SFL.reduce((a, [k, , w]) => a + (fl[k] ? w : 0), 0)));
  const roe = (r) => { const per = num(r.per), pbr = num(r.pbr); return per && per > 0 && pbr && pbr > 0 ? pbr / per * 100 : 0; };
  const clp = (x, a, b) => Math.min(1, Math.max(0, (x - a) / (b - a)));
  function buffett(r) {
    const px = num(r.px), per = num(r.per); if (!px || !per || per <= 0) return null;
    const R = roe(r), po = num(r.po) || 0, g = Math.min(5, Math.max(0, R * (1 - Math.min(100, po) / 100))) / 100, iv = (px / per) * (1 + g) / (0.10 - g);
    return {R, iv, b: iv * 0.75, s: iv * 1.5};
  }
  function buffettScore(r) {
    const B = buffett(r); if (!B) return 0;
    const eq = num(r.eq) || 0, opm = num(r.opm) || 0, yr = num(r.yr) || 0;
    return jround(100 * (0.3 * clp(B.R, 5, 20) + 0.2 * clp(eq, 20, 70) + 0.2 * clp(opm, 5, 20) + 0.15 * (r.cut ? 0 : clp(yr, 0, 10)) + 0.15 * clp(B.iv / num(r.px) - 1, 0, 0.5)));
  }
  const normW = (w) => { const t = (w.m + w.q + w.b + w.s) || 1; return {m: w.m / t, q: w.q / t, b: w.b / t, s: w.s / t}; };
  function blended(r, fl, W, reg, stopPct, ownBuy) {
    const ra = adjustPeak(r, fl), z = band(ra);
    const M = z && z.ok ? {b: (z.lo + z.hi) / 2, s: z.sell} : null;
    const m60 = num(r.m60), atr = num(r.atr), px = num(r.px);
    const Q = m60 && atr ? {b: m60, s: m60 + 4 * atr} : null, B = buffett(ra);
    const parts = [[M, W.m, 'm'], [Q, W.q, 'q'], [B, W.b, 'b']].filter(([p, wt]) => p && wt > 0);
    if (!parts.length) return null;
    const sw = parts.reduce((a, p) => a + p[1], 0), mix = (f) => parts.reduce((a, p) => a + p[0][f] * p[1], 0) / sw;
    const b = mix('b') * reg.bm, own = !!(ownBuy && ownBuy > 0), e = own ? ownBuy : Math.min(b, px), pm = reg.pm, el = reg.split ? e * 0.8 : e;
    const L = {m: el * (1 - stopPct * pm / 100), q: atr ? el - 2 * atr * pm : el * (1 - stopPct * pm / 100), b: el * (1 - 0.25 * pm)};
    for (const p of parts) p[0].l = L[p[2]];
    return {b, s: mix('s') * reg.sm, l: mix('l'), own, e, M, Q, B};
  }
  const signal = (r, p) => (!p ? ['', '계산 불가'] : r.px <= p.l ? ['r', '손절 신호'] : r.px >= p.s ? ['y', '매도 신호'] : r.px <= p.b ? ['g', '매수 신호'] : ['', '보유·관망']);
  const winProb = (fs) => Math.min(0.65, Math.max(0.35, 0.45 + 0.15 * (fs - 50) / 50));
  function kelly(o, kf, reg, cap) {
    const p = o.p; if (!p) return {f: 0, why: '가격 없음'};
    const e = p.e, up = p.s - e, dn = e - p.l; if (up <= 0 || dn <= 0) return {f: 0, why: '손익비 계산 불가'};
    const b = up / dn, pw = winProb(o.fs), f = kf * reg.km * (pw - (1 - pw) / b);
    return f <= 0 ? {f: 0, b, pw, why: '우위 없음'} : {f: Math.min(f, cap / 100), b, pw, capped: f > cap / 100};
  }
  const DEFAULTS = {weights: {m: 5, q: 5, b: 5, s: 3}, stop_pct: 10, kelly_fraction: 0.5, cap_pct: 25, n_pick: 5};
  function evaluate(rows, qual, settings, ownBuys) {
    qual = qual || {}; ownBuys = ownBuys || {};
    const st = {...DEFAULTS, ...(settings || {})}; st.weights = {...DEFAULTS.weights, ...(st.weights || {})};
    const reg = regime(qual.market), W = normW(st.weights), sf = qual.stocks || {}, qs = quantScores(rows);
    const results = rows.map((r, i) => {
      const fl = sf[r.n] || {}, g = grade(r), ms = g.x ? 0 : jround(g.sc / 14 * 100), bs = buffettScore(adjustPeak(r, fl)), ss = qualScore(fl);
      const fs = jround(W.m * ms + W.q * qs[i] + W.b * bs + W.s * ss), p = blended(r, fl, W, reg, st.stop_pct, num(ownBuys[r.n])), [color, text] = signal(r, p);
      return {r, flags: fl, grade: g, ms, qs: qs[i], bs, ss, fs, p, color, signal: text, roe: roe(r), overheated: (num(r.rsi) || 0) >= 70};
    });
    const n = Math.max(3, Math.min(5, Math.trunc(st.n_pick)));
    const topM = results.filter((o) => !o.grade.x).sort((a, b) => b.ms - a.ms || (num(b.r.dy) || 0) - (num(a.r.dy) || 0)).slice(0, n);
    const topQ = results.filter((o) => (num(o.r.per) || 0) > 0).sort((a, b) => b.qs - a.qs).slice(0, n);
    const topB = results.filter((o) => (num(o.r.per) || 0) > 0).sort((a, b) => b.bs - a.bs).slice(0, n);
    const final = results.filter((o) => !o.grade.x).sort((a, b) => b.fs - a.fs).slice(0, n);
    const ks = final.map((o) => [o, kelly(o, st.kelly_fraction, reg, st.cap_pct)]);
    const raw = ks.reduce((a, [, k]) => a + k.f, 0), scale = raw > reg.eq ? reg.eq / raw : 1;
    for (const [o, k] of ks) { k.f *= scale; k.scaled = scale < 1; o.kelly = k; }
    return {regime: reg, weights: W, settings: st, results, top: {m: topM, q: topQ, b: topB, final}, equity: raw * scale, cash: Math.max(0, 1 - raw * scale)};
  }
  // 투자원칙 가격: 손절가 = 방법론 손절가와 기준가 × (1 − stop) 중 높은 값 (호가 올림)
  function finalPrices(o, avg, stopPct, override) {
    const p = o.p; if (!p) return null;
    const cur = o.r.cur, px = o.r.px, e = Math.min(p.b, px), ref = avg ? avg : e, cstop = ref * (1 - stopPct / 100), l = Math.max(p.l, cstop);
    const rec = {b: roundPrice(p.b, cur), s: roundPrice(p.s, cur), l: ceilPrice(l, cur)};
    const out = {...rec}; let src = '추천';
    if (override) for (const k of ['b', 's', 'l']) { const v = num(override[k]); if (v && v > 0) { out[k] = roundPrice(v, cur); src = '확정'; } }
    return {...out, rec, ref, charter_stop: ceilPrice(cstop, cur), method_stop: roundPrice(p.l, cur), src, held: !!avg};
  }
  function allocation(final, fps, kf, reg, capPct, cashMinPct) {
    const eqCap = Math.min(reg.eq, 1 - cashMinPct / 100), items = [];
    for (const o of final) {
      const n = o.r.n, fp = fps[n], it = {n, fs: o.fs, f: 0};
      if (!fp) it.why = '가격 없음';
      else { const e = fp.ref, up = fp.s - e, dn = e - fp.l;
        if (up <= 0 || dn <= 0) it.why = '손익비 계산 불가';
        else { const b = up / dn, pw = winProb(o.fs), f = kf * reg.km * (pw - (1 - pw) / b); it.b = b; it.pw = pw;
          if (f <= 0) it.why = '우위 없음'; else { it.f = Math.min(f, capPct / 100); it.capped = f > capPct / 100; } } }
      items.push(it);
    }
    const raw = items.reduce((a, i) => a + i.f, 0), scale = raw > eqCap ? eqCap / raw : 1;
    for (const i of items) { i.f *= scale; i.scaled = scale < 1; }
    return {items, equity: raw * scale, cash: Math.max(0, 1 - raw * scale), eq_cap: eqCap};
  }
  // 한 번에: 평가 → 투자원칙 가격 → 비중
  function run(universe, qual, settings, ownBuys, overrides, charter) {
    const ev = evaluate(universe, qual, settings, ownBuys), fps = {};
    for (const o of ev.results) fps[o.r.n] = finalPrices(o, num(ownBuys?.[o.r.n]), charter.stop_pct, overrides?.[o.r.n]);
    ev.fps = fps;
    ev.alloc = allocation(ev.top.final, fps, ev.settings.kelly_fraction, ev.regime, ev.settings.cap_pct, charter.cash_pct);
    return ev;
  }
  return {RULES, HEAT, FEAR, SFL, NOW, num, tick, roundPrice, grade, band, regime, roe, winProb, evaluate, finalPrices, allocation, run, normW, signal};
})();
if (typeof module !== 'undefined') module.exports = ENG;

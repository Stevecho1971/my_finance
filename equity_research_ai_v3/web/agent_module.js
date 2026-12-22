// ═══════════════ AI 에이전트 최종 점검 (대화) ═══════════════
// NAS 의 /api/v3/agent 로 대화를 보낸다. 에이전트는 읽기 전용 도구로 확인하고, 가격 변경은 '제안 카드'로만 돌려준다.
// '슬라이더에 적용'을 눌러야 초안에 들어가고, '확정'을 눌러야 저장된다. 주문은 하지 않는다.
const AGENT_QUICK = ['확정 전에 전체 점검해줘', '손절가가 투자원칙에 맞는지 봐줘', '손익비가 낮은 종목이 있어?', '국내·해외 배분 괜찮아?', '가장 위험한 종목 하나만 짚어줘'];
S.chat = S.chat || []; S.chatBusy = false;

function mdLite(t) {
  return esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/^[-•] (.*)$/gm, '<span style="display:block;padding-left:14px;text-indent:-10px">• $1</span>').replace(/\n/g, '<br>');
}
function proposalCard(p, mi, pi) {
  const s = stockBy(p.n), cur = p.cur, cell = (k, l, c) => `<td class="${c}">${p.before[k] == null ? '-' : fmtPx(p.before[k], cur)} → <b>${fmtPx(p[k], cur)}</b></td>`;
  const now = s ? priceOf(s) : null, applied = now && now.b === p.b && now.s === p.s && now.l === p.l;
  return `<div class="muted-box" style="border:1px solid var(--ac);display:flex;flex-direction:column;gap:6px;padding:10px 12px">
    <div class="row between"><b>제안 · ${esc(p.n)}</b><span class="sub">손익비 ${p.rr ? '1:' + Number(p.rr).toFixed(1) : '-'}</span></div>
    <div class="scroll"><table class="t" style="font-size:12px"><thead><tr><th>매수</th><th>매도</th><th>손절</th></tr></thead><tbody><tr>${cell('b', '매수', 'c-g')}${cell('s', '매도', 'c-y')}${cell('l', '손절', 'c-r')}</tr></tbody></table></div>
    <span style="font-size:13px">${esc(p.reason)}</span>${(p.notes || []).length ? `<span class="sub" style="font-size:12px">${p.notes.map(esc).join(' · ')}</span>` : ''}
    ${applied ? '<span class="c-g bold" style="font-size:13px">✓ 슬라이더에 적용됨 · 확정 버튼을 눌러야 저장됩니다</span>'
      : `<div class="row"><button class="btn sm pri" data-act="agApply" data-mi="${mi}" data-pi="${pi}" ${s ? '' : 'disabled'}>슬라이더에 적용</button><span class="sub" style="font-size:11px">적용해도 확정 전에는 저장되지 않아요</span></div>`}
  </div>`;
}
function agentPanel() {
  const meta = S.v.meta?.llm || {}, on = S.demo || meta.enabled;
  const msgs = S.chat.map((m, mi) => m.role === 'user'
    ? `<div style="align-self:flex-end;max-width:88%;background:#1E3A5F;border-radius:14px 14px 4px 14px;padding:8px 12px;font-size:14px">${mdLite(m.content)}</div>`
    : `<div style="align-self:flex-start;max-width:96%;display:flex;flex-direction:column;gap:6px">
        ${(m.tools || []).length ? `<div class="row" style="gap:4px">${m.tools.map((t) => `<span class="pill ${t.ok ? 'c-m' : 'c-r'}" style="font-size:11px;font-weight:500">🔎 ${esc(t.label)}</span>`).join('')}</div>` : ''}
        <div style="background:var(--pn2);border-radius:14px 14px 14px 4px;padding:8px 12px;font-size:14px;${m.err ? 'color:var(--r)' : ''}">${mdLite(m.content)}</div>
        ${(m.proposals || []).map((p, pi) => proposalCard(p, mi, pi)).join('')}
        ${m.meta ? `<span class="sub" style="font-size:11px">${esc(m.meta)}</span>` : ''}
      </div>`).join('');
  return `<section class="card" style="border-color:var(--ac);gap:10px" aria-label="AI 에이전트 최종 점검">
    <div class="row between"><h2>AI 에이전트 최종 점검 <span class="sub">대화로 확인</span></h2>
      ${S.chat.length ? '<button class="btn sm" data-act="agClear">대화 지우기</button>' : ''}</div>
    ${!on ? '<p class="sub">AI 에이전트가 꺼져 있습니다. NAS .env 에 ANTHROPIC_API_KEY 를 넣으면 켜집니다.</p>' : ''}
    <div id="agMsgs" role="log" aria-live="polite" style="display:flex;flex-direction:column;gap:10px;max-height:520px;overflow:auto">
      ${msgs || `<p class="sub" style="margin:0">지금 화면의 초안 가격 그대로 점검합니다. 에이전트는 점수·Risk Gate·가격·리밸런싱을 직접 조회하고, 가격을 바꿀 필요가 있으면 규칙을 통과한 값만 제안 카드로 보여줘요.${S.demo ? '<br><span class="c-y">예시 모드에서는 규칙 점검으로 만든 예시 답이 나옵니다.</span>' : ''}</p>`}
      ${S.chatBusy ? '<div class="sub" style="font-size:13px">에이전트가 확인 중… (조회 → 점검 → 답변)</div>' : ''}
    </div>
    <div class="row" style="gap:6px">${AGENT_QUICK.map((q) => `<button class="btn sm" data-act="agQuick" data-q="${esc(q)}" ${S.chatBusy || !on ? 'disabled' : ''}>${esc(q)}</button>`).join('')}</div>
    <div class="row" style="align-items:flex-end;gap:8px;flex-wrap:nowrap">
      <textarea id="agIn" class="txt" rows="2" maxlength="2000" style="flex:1 1 auto;min-height:48px;padding:10px;font-size:16px" placeholder="예: 삼성전자 손절가를 더 올려도 될까?" aria-label="에이전트에게 질문" ${on ? '' : 'disabled'}>${esc(S.agDraft || '')}</textarea>
      <button class="btn pri" data-act="agSend" ${S.chatBusy || !on ? 'disabled' : ''} style="min-height:48px">보내기</button></div>
    <p class="sub" style="font-size:12px;margin:0">에이전트는 조회·계산·제안만 하고 저장·확정·주문은 하지 않습니다. 대화 한 번이 AI 사용 1회(오늘 ${meta.today ?? 0}/${meta.limit ?? '-'}회)입니다. 정한 규칙을 계산한 참고 의견이며 투자 권유가 아닙니다.</p>
  </section>`;
}
function refreshAgent(scroll = true) {
  const el = $('#agentPanel'); if (!el || S.tab !== 'portfolio') return;
  const ta = $('#agIn'); if (ta) S.agDraft = ta.value;
  el.innerHTML = agentPanel();
  if (scroll) { const box = $('#agMsgs'); if (box) box.scrollTop = box.scrollHeight; }
}

// 예시 모드: 서버 없이 규칙 점검 결과로 만든 답 (실제 에이전트가 어떻게 보이는지 보여주는 용도)
function demoAgent(q) {
  const f = draftFindings(), list = portStocks().filter((s) => s.prices), stopPct = S.v.charter.stop_pct;
  const tools = [{label: '포트폴리오 조회', ok: true}], proposals = [];
  const lines = [], n = [0, 1, 2].map((lv) => f.filter((x) => x.lv === lv).length);
  lines.push(`**위반 ${n[0]} · 경고 ${n[1]} · 참고 ${n[2]}** (지금 화면의 초안 기준)`);
  f.slice(0, 5).forEach((x) => lines.push(`- [${x.level}] ${x.text}`));
  let target = list.find((s) => priceOf(s).l < s.prices.ref * (1 - stopPct / 100) - 1e-9);
  if (!target) target = list.map((s) => [s, rrOf(s.px, priceOf(s))]).filter(([, r]) => r != null && r < 1.5).sort((a, b) => a[1] - b[1])[0]?.[0];
  if (target) {
    const p = priceOf(target), ref = target.prices.ref, st = tickOf(target.px, target.cur);
    const line = Math.ceil(ref * (1 - stopPct / 100) / st - 1e-9) * st, l = Math.max(p.l, line);
    const e = Math.min(p.b, target.px), sNeed = e > l ? Math.ceil((e + 1.5 * (e - l)) / st) * st : p.s, s = Math.max(p.s, sNeed);
    const rr = rrOf(target.px, {b: p.b, s, l});
    tools.push({label: '종목 조회 · ' + target.n, ok: true}, {label: '가격 규칙 점검 · ' + target.n, ok: true}, {label: '가격 제안 · ' + target.n, ok: true});
    proposals.push({n: target.n, cur: target.cur, b: p.b, s, l, rr, before: {...p}, reason: `손절가를 투자원칙 손절선(${fmtPx(line, target.cur)}) 이상으로 맞추고 손익비 1:1.5 이상이 되도록 한 값입니다.`, notes: []});
    lines.push('', `**${target.n}**을 먼저 보시길 권해요. 규칙을 통과하는 가격을 제안 카드로 남겼어요. 적용 여부와 확정은 직접 정하세요.`);
  } else lines.push('', '손절가·손익비 기준으로 바로 고칠 종목은 없어요. 남은 경고를 보고 확정 여부를 정하세요.');
  lines.push('', `(예시 모드 답변입니다. NAS에 연결하면 Claude 에이전트가 “${q.slice(0, 30)}”에 맞춰 답해요.)`);
  return {ok: true, reply: lines.join('\n'), tools, proposals, model: '예시', seconds: 0};
}

async function agentSend(q) {
  q = (q || '').trim(); if (!q || S.chatBusy) return;
  S.chat.push({role: 'user', content: q.slice(0, 2000)}); S.agDraft = ''; S.chatBusy = true; refreshAgent();
  let r;
  try {
    if (S.demo) { await new Promise((ok) => setTimeout(ok, 400)); r = demoAgent(q); }
    else r = await api('/api/v3/agent', {method: 'POST', body: JSON.stringify({messages: S.chat.filter((m) => !m.err).map(({role, content}) => ({role, content})).slice(-20), draft: S.draft})});
  } catch (e) { r = {ok: false, error: e.message}; }
  S.chatBusy = false;
  if (r.ok) {
    S.chat.push({role: 'assistant', content: r.reply, tools: r.tools || [], proposals: r.proposals || [],
      meta: `${r.model}${r.seconds ? ' · ' + r.seconds + '초' : ''}${r.calls_today ? ' · 오늘 ' + r.calls_today + '회' : ''}${r.at ? ' · ' + r.at : ''}`});
    if (S.v.meta?.llm && r.calls_today) S.v.meta.llm.today = r.calls_today;
  } else { S.chat.pop(); S.chat.push({role: 'user', content: q}, {role: 'assistant', content: r.error || '실패했습니다', err: true, tools: r.tools || []}); }
  refreshAgent();
}
function agentAct(name, el) {
  switch (name) {
    case 'agSend': return agentSend($('#agIn')?.value);
    case 'agQuick': return agentSend(el.dataset.q);
    case 'agClear': S.chat = []; return refreshAgent();
    case 'agApply': { const p = S.chat[+el.dataset.mi]?.proposals?.[+el.dataset.pi]; const s = p && stockBy(p.n); if (!s) return;
      S.draft[s.n] = {b: p.b, s: p.s, l: p.l}; const y = window.scrollY; render(); window.scrollTo(0, y); toast(`${s.n} 제안 가격을 슬라이더에 적용했어요. 확정을 눌러야 저장됩니다`); return scheduleReview(); }
  }
}
const AGENT_ACTS = new Set(['agSend', 'agQuick', 'agClear', 'agApply']);
document.addEventListener('keydown', (ev) => { if (ev.target.id === 'agIn' && ev.key === 'Enter' && (ev.metaKey || ev.ctrlKey)) { ev.preventDefault(); agentSend(ev.target.value); } });
document.addEventListener('input', (ev) => { if (ev.target.id === 'agIn') S.agDraft = ev.target.value; });

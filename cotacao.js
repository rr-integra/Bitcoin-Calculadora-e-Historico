/* Cotação atual do Bitcoin, renovada a cada 2 minutos no navegador.
   Fonte: CoinGecko; reserva: Binance. O histórico (data.json) continua diário. */
(() => {
  const CADA = 2 * 60 * 1000;
  const kpis = document.getElementById('kpis');
  if (!kpis) return;
  const css = document.createElement('style');
  css.textContent = `.agora{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 16px;margin-top:20px;padding:14px 16px;border:1px solid var(--line);border-left:4px solid var(--green);border-radius:14px;background:var(--panel)}
.agora[hidden]{display:none}.agora small{font-size:13px;font-weight:600;color:var(--muted)}.agora strong{font-size:clamp(24px,2.8vw,34px);line-height:1.2;color:var(--head)}.agora span{font-size:14px}.agora a{color:inherit}`;
  document.head.append(css);
  const box = document.createElement('div');
  box.className = 'agora';
  box.hidden = true;
  kpis.before(box);

  const f = (v, d) => new Intl.NumberFormat('pt-BR', {minimumFractionDigits: d, maximumFractionDigits: d}).format(v);
  const ler = async url => {
    const r = await fetch(url, {cache: 'no-store', signal: AbortSignal.timeout(15000)});
    if (!r.ok) throw new Error(r.status);
    return r.json();
  };
  const coingecko = async () => {
    const b = (await ler('https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=brl,usd&include_24hr_change=true&include_last_updated_at=true')).bitcoin;
    return {brl: b.brl, usd: b.usd, v: b.brl_24h_change, t: b.last_updated_at * 1000, nome: 'CoinGecko', link: 'https://www.coingecko.com/'};
  };
  const binance = async () => {
    const u = 'https://data-api.binance.vision/api/v3/ticker/24hr?symbol=';
    const [r, d] = await Promise.all([ler(u + 'BTCBRL'), ler(u + 'BTCUSDT')]);
    return {brl: +r.lastPrice, usd: +d.lastPrice, v: +r.priceChangePercent, t: r.closeTime, nome: 'Binance', link: 'https://www.binance.com/'};
  };

  let ultima = 0, ocupado = false;
  async function atualizar() {
    if (ocupado) return;
    ocupado = true;
    ultima = Date.now();
    try {
      let q;
      try { q = await coingecko(); if (!(q.brl > 0 && q.usd > 0)) throw 0; } catch (e) { q = await binance(); }
      if (!(q.brl > 0 && q.usd > 0)) return;
      const hora = new Date(q.t).toLocaleString('pt-BR', {day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit'});
      const sinal = q.v > 0 ? '+' : q.v < 0 ? '−' : '';
      box.innerHTML = `<small>Cotação atual</small><strong class="num">R$ ${f(q.brl, 2)}</strong><span class="num">US$ ${f(q.usd, 2)}</span><span class="${q.v < 0 ? 'down' : 'up'}"><b>${sinal}${f(Math.abs(q.v), 2)}%</b> em 24 h</span><span class="muted">${hora} · atualiza a cada 2 minutos · <a href="${q.link}" rel="noopener">${q.nome}</a></span>`;
      box.hidden = false;
       const rodape = document.getElementById('upd-cot');
       if (rodape) rodape.textContent = `Cotação: ${new Date(q.t).toLocaleString('pt-BR', {dateStyle: 'short', timeStyle: 'short'})}.`;
    } catch (e) { /* sem rede: mantém a última cotação, com o horário dela */ }
    finally { ocupado = false; }
  }
  atualizar();
  setInterval(atualizar, CADA);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - ultima >= CADA) atualizar(); });
})();

/* Prediction Market Bot Dashboard */

let pnlChart = null;
let refreshInterval = null;

async function fetchJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return r.json();
}

function fmtUSD(v) {
  if (v === null || v === undefined) return '—';
  const n = parseFloat(v);
  const prefix = n >= 0 ? '+$' : '-$';
  return (n < 0 ? '-$' : '$') + Math.abs(n).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
}

function fmtPct(v) {
  if (v === null || v === undefined) return '—';
  return (parseFloat(v) * 100).toFixed(1) + '%';
}

function fmtNum(v, digits = 3) {
  if (v === null || v === undefined) return '—';
  return parseFloat(v).toFixed(digits);
}

function colorClass(v, threshold = 0) {
  const n = parseFloat(v);
  if (isNaN(n)) return 'neutral';
  return n > threshold ? 'positive' : n < threshold ? 'negative' : 'neutral';
}

function pillClass(platform) {
  return platform === 'polymarket' ? 'pill-purple' : 'pill-blue';
}

function directionPill(dir) {
  return dir === 'yes'
    ? '<span class="pill pill-green">YES</span>'
    : '<span class="pill pill-red">NO</span>';
}

function outcomePill(outcome) {
  if (!outcome) return '<span class="pill pill-yellow">OPEN</span>';
  return outcome === 'won'
    ? '<span class="pill pill-green">WON</span>'
    : '<span class="pill pill-red">LOST</span>';
}

function timeAgo(ts) {
  if (!ts) return '—';
  const d = new Date(ts + (ts.endsWith('Z') ? '' : 'Z'));
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return `${Math.round(diff)}s ago`;
  if (diff < 3600) return `${Math.round(diff / 60)}m ago`;
  if (diff < 86400) return `${Math.round(diff / 3600)}h ago`;
  return `${Math.round(diff / 86400)}d ago`;
}

async function updateStatus() {
  try {
    const data = await fetchJSON('/api/status');
    const dot = document.getElementById('statusDot');
    const text = document.getElementById('statusText');
    const detail = document.getElementById('detailStatus');
    const lastRun = document.getElementById('lastRun');
    const cfg = document.getElementById('configSummary');

    const statusStr = data.status || 'idle';
    dot.className = 'status-dot';
    if (data.running) dot.classList.add('active');
    else if (statusStr.startsWith('error')) dot.classList.add('error');

    const statusMap = {
      idle: '⏸ Idle',
      scanning: '🔍 Scanning markets...',
      compounding: '📊 Calculating performance...',
      stopped: '⛔ Stopped (kill switch)',
    };
    const label = statusStr.startsWith('researching') ? '📖 Researching market...'
      : statusStr.startsWith('predicting') ? '🤖 Predicting probability...'
      : statusStr.startsWith('error') ? `⚠ Error: ${statusStr.slice(6)}`
      : (statusMap[statusStr] || statusStr);

    text.textContent = label;
    if (detail) detail.textContent = label;
    if (lastRun) lastRun.textContent = data.last_run ? timeAgo(data.last_run) : 'Never';

    if (cfg && data.config) {
      cfg.innerHTML = [
        `Min edge: <span style="color:var(--text)">${fmtPct(data.config.min_edge)}</span>`,
        `Kelly: <span style="color:var(--text)">${fmtPct(data.config.kelly_fraction)}</span>`,
        `Interval: <span style="color:var(--text)">${data.config.scan_interval}s</span>`,
      ].join('<br>');
    }
  } catch (e) {
    console.error('Status fetch error:', e);
  }
}

async function updatePerformance() {
  try {
    const data = await fetchJSON('/api/performance');
    const p = data.performance || {};
    const initial = data.initial_bankroll || 10000;

    const bankrollEl = document.getElementById('statBankroll');
    const pnlEl = document.getElementById('statPnl');
    if (bankrollEl) {
      const br = p.bankroll ?? initial;
      bankrollEl.textContent = '$' + br.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
      bankrollEl.className = `stat-value ${colorClass(br - initial)}`;
    }
    if (pnlEl) {
      const pnl = p.total_pnl ?? 0;
      pnlEl.textContent = (pnl >= 0 ? '+' : '') + '$' + Math.abs(pnl).toFixed(2) + ' total';
      pnlEl.className = `stat-sub ${colorClass(pnl)}`;
    }

    const set = (id, val, cls) => {
      const el = document.getElementById(id);
      if (el) { el.textContent = val; if (cls) el.className = `stat-value ${cls}`; }
    };

    const wr = p.win_rate ?? 0;
    set('statWinRate', fmtPct(wr), colorClass(wr - 0.5));
    set('statTrades', null);
    const tradesEl = document.getElementById('statTrades');
    if (tradesEl) tradesEl.textContent = `${p.total_trades ?? 0} closed trades`;

    const sharpe = p.sharpe_ratio ?? 0;
    set('statSharpe', fmtNum(sharpe, 2), colorClass(sharpe - 1));

    const dd = p.max_drawdown ?? 0;
    const ddEl = document.getElementById('statDrawdown');
    if (ddEl) {
      ddEl.textContent = fmtPct(dd);
      ddEl.className = `stat-value ${dd > 0.08 ? 'negative' : dd > 0.04 ? 'negative' : 'positive'}`;
    }

    const pf = p.profit_factor ?? 0;
    set('statPF', fmtNum(pf, 2), colorClass(pf - 1));

    const brier = p.brier_score ?? 0;
    const brierEl = document.getElementById('statBrier');
    if (brierEl) {
      brierEl.textContent = fmtNum(brier, 4);
      brierEl.className = `stat-value ${brier < 0.25 ? 'positive' : 'negative'}`;
    }

    const dpnl = p.daily_pnl ?? 0;
    const dpnlEl = document.getElementById('statDailyPnl');
    if (dpnlEl) {
      dpnlEl.textContent = (dpnl >= 0 ? '+' : '') + '$' + Math.abs(dpnl).toFixed(2);
      dpnlEl.className = `stat-value ${colorClass(dpnl)}`;
    }
    const dlEl = document.getElementById('statDailyLimit');
    if (dlEl) dlEl.textContent = `Limit: -$${(initial * 0.15).toFixed(0)}`;

    updateChart(data.chart_data, initial);
  } catch (e) {
    console.error('Performance fetch error:', e);
  }
}

function updateChart(chartData, initial) {
  const ctx = document.getElementById('pnlChart');
  if (!ctx) return;

  const labels = chartData?.labels ?? [];
  const values = chartData?.bankroll ?? [];

  if (!labels.length) {
    labels.push('Start', 'Now');
    values.push(initial, initial);
  }

  const shortLabels = labels.map(l => {
    if (!l) return '';
    const d = new Date(l + (l.endsWith('Z') ? '' : 'Z'));
    return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  });

  const color = values[values.length - 1] >= values[0] ? '#00c97a' : '#ff4757';

  if (pnlChart) {
    pnlChart.data.labels = shortLabels;
    pnlChart.data.datasets[0].data = values;
    pnlChart.data.datasets[0].borderColor = color;
    pnlChart.data.datasets[0].backgroundColor = color + '18';
    pnlChart.update('none');
    return;
  }

  pnlChart = new Chart(ctx, {
    type: 'line',
    data: {
      labels: shortLabels,
      datasets: [{
        label: 'Bankroll',
        data: values,
        borderColor: color,
        backgroundColor: color + '18',
        borderWidth: 1.5,
        fill: true,
        tension: 0.3,
        pointRadius: values.length > 30 ? 0 : 2,
        pointHoverRadius: 4,
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: 'index', intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: {
          backgroundColor: '#1e1e1e',
          borderColor: '#2a2a2a',
          borderWidth: 1,
          titleColor: '#666',
          bodyColor: '#e0e0e0',
          callbacks: {
            label: ctx => '$' + ctx.raw.toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ','),
          }
        }
      },
      scales: {
        x: {
          grid: { color: '#1a1a1a' },
          ticks: { color: '#555', font: { family: 'Courier New', size: 10 }, maxTicksLimit: 8 },
        },
        y: {
          grid: { color: '#1a1a1a' },
          ticks: {
            color: '#555', font: { family: 'Courier New', size: 10 },
            callback: v => '$' + v.toFixed(0).replace(/\B(?=(\d{3})+(?!\d))/g, ',')
          },
        }
      }
    }
  });
}

async function updateTrades() {
  try {
    const data = await fetchJSON('/api/trades');
    const open = data.open ?? [];
    const recent = data.recent ?? [];

    const openEl = document.getElementById('openPositions');
    const openCount = document.getElementById('openCount');
    if (openCount) openCount.textContent = open.length;

    if (openEl) {
      if (!open.length) {
        openEl.innerHTML = '<div class="empty">No open positions</div>';
      } else {
        openEl.innerHTML = `
          <table>
            <thead><tr>
              <th>Platform</th><th>Market</th><th>Dir</th>
              <th>Entry</th><th>Pred%</th><th>Edge</th>
              <th>Size</th><th>Opened</th>
            </tr></thead>
            <tbody>${open.map(t => `
              <tr>
                <td><span class="pill ${pillClass(t.platform)}">${t.platform.toUpperCase()}</span></td>
                <td><span class="truncate" title="${t.market_title}">${t.market_title}</span></td>
                <td>${directionPill(t.direction)}</td>
                <td>${parseFloat(t.entry_price).toFixed(4)}</td>
                <td>${fmtPct(t.predicted_prob)}</td>
                <td class="${colorClass(t.edge)}">${(parseFloat(t.edge) * 100).toFixed(1)}%</td>
                <td>$${parseFloat(t.position_size_usd).toFixed(0)}</td>
                <td style="color:var(--muted)">${timeAgo(t.created_at)}</td>
              </tr>`).join('')}
            </tbody>
          </table>`;
      }
    }

    const recentEl = document.getElementById('recentTrades');
    if (recentEl) {
      const closed = recent.filter(t => t.status === 'closed').slice(0, 20);
      if (!closed.length) {
        recentEl.innerHTML = '<div class="empty">No completed trades yet</div>';
      } else {
        recentEl.innerHTML = `
          <table>
            <thead><tr>
              <th>Platform</th><th>Market</th><th>Dir</th>
              <th>P&L</th><th>Outcome</th><th>Closed</th>
            </tr></thead>
            <tbody>${closed.map(t => `
              <tr>
                <td><span class="pill ${pillClass(t.platform)}">${t.platform.toUpperCase()}</span></td>
                <td><span class="truncate" title="${t.market_title}">${t.market_title}</span></td>
                <td>${directionPill(t.direction)}</td>
                <td class="${colorClass(t.pnl)}">${t.pnl !== null ? (t.pnl >= 0 ? '+' : '') + '$' + Math.abs(t.pnl).toFixed(2) : '—'}</td>
                <td>${outcomePill(t.outcome)}</td>
                <td style="color:var(--muted)">${timeAgo(t.closed_at)}</td>
              </tr>`).join('')}
            </tbody>
          </table>`;
      }
    }
  } catch (e) {
    console.error('Trades fetch error:', e);
  }
}

async function updateFailures() {
  try {
    const data = await fetchJSON('/api/failures');
    const failures = data.failures ?? [];
    const el = document.getElementById('failureLog');
    if (!el) return;

    if (!failures.length) {
      el.innerHTML = '<div class="empty">No failures logged yet — great start!</div>';
      return;
    }

    el.innerHTML = failures.slice(0, 8).map(f => `
      <div class="failure-item">
        <div class="type">${f.failure_type}</div>
        <div class="market">${f.market_title || 'Unknown market'}</div>
        <div class="lesson">${f.lesson}</div>
        <div style="color:var(--muted);font-size:10px;margin-top:4px;">${timeAgo(f.created_at)}</div>
      </div>`).join('');
  } catch (e) {
    console.error('Failures fetch error:', e);
  }
}

async function triggerRun() {
  try {
    await fetch('/api/run', { method: 'POST' });
    showToast('Pipeline triggered!');
    setTimeout(updateAll, 2000);
  } catch (e) {
    showToast('Error triggering pipeline');
  }
}

function showToast(msg) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg;
  el.style.display = 'block';
  setTimeout(() => { el.style.display = 'none'; }, 3000);
}

async function updateAll() {
  await Promise.all([
    updateStatus(),
    updatePerformance(),
    updateTrades(),
    updateFailures(),
  ]);
  const el = document.getElementById('lastUpdate');
  if (el) el.textContent = 'Last updated: ' + new Date().toLocaleTimeString();
}

document.addEventListener('DOMContentLoaded', () => {
  updateAll();
  refreshInterval = setInterval(updateAll, 30000);
});

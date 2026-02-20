"""Interactive HTML dashboard generator using Chart.js.

Produces a self-contained HTML file with:
- Interactive charts (hover, filter by category)
- Comparison tables with sorting
- Responsive layout
"""

import json
import os
from datetime import datetime
from typing import Dict, List, Optional

import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from analysis.stats import (
    BenchmarkSummary, PairedResult, compute_category_summaries,
)


def _pairs_to_json(pairs: List[PairedResult]) -> str:
    """Convert paired results to JSON for embedding in HTML."""
    data = []
    for p in pairs:
        entry = {
            "test_id": p.test_id,
            "category": p.category,
        }
        if p.without:
            entry["without"] = {
                "time": p.without.wall_time_s,
                "tokens": p.without.total_tokens,
                "input_tokens": p.without.input_tokens,
                "output_tokens": p.without.output_tokens,
                "cache_read": p.without.cache_read_tokens,
                "cache_write": p.without.cache_creation_tokens,
                "turns": p.without.num_turns,
                "cost": p.without.cost_usd,
                "accuracy": p.without.accuracy_score,
                "files_ref": p.without.files_referenced,
            }
        if p.with_sr:
            entry["with_sr"] = {
                "time": p.with_sr.wall_time_s,
                "tokens": p.with_sr.total_tokens,
                "input_tokens": p.with_sr.input_tokens,
                "output_tokens": p.with_sr.output_tokens,
                "cache_read": p.with_sr.cache_read_tokens,
                "cache_write": p.with_sr.cache_creation_tokens,
                "turns": p.with_sr.num_turns,
                "cost": p.with_sr.cost_usd,
                "accuracy": p.with_sr.accuracy_score,
                "files_ref": p.with_sr.files_referenced,
            }
        data.append(entry)
    return json.dumps(data, indent=2)


def generate_html_dashboard(
    pairs: List[PairedResult],
    summary: BenchmarkSummary,
    project_dir: str,
    output_path: str,
) -> str:
    """Generate a self-contained interactive HTML dashboard."""
    data_json = _pairs_to_json(pairs)
    cat_summaries = compute_category_summaries(pairs)
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>StreamRAG Benchmark Dashboard</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
  :root {{
    --blue: #2563EB;
    --gray: #6B7280;
    --green: #10B981;
    --red: #EF4444;
    --bg: #F9FAFB;
    --card: #FFFFFF;
    --border: #E5E7EB;
    --text: #111827;
    --text-light: #6B7280;
  }}
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: var(--bg); color: var(--text); }}
  .container {{ max-width: 1400px; margin: 0 auto; padding: 24px; }}
  h1 {{ font-size: 28px; margin-bottom: 4px; }}
  .subtitle {{ color: var(--text-light); margin-bottom: 24px; font-size: 14px; }}
  .grid {{ display: grid; gap: 20px; }}
  .grid-2 {{ grid-template-columns: 1fr 1fr; }}
  .grid-4 {{ grid-template-columns: repeat(4, 1fr); }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 20px; }}
  .card h3 {{ font-size: 14px; color: var(--text-light); text-transform: uppercase; letter-spacing: 0.05em; margin-bottom: 8px; }}
  .metric {{ font-size: 32px; font-weight: 700; }}
  .metric-sub {{ font-size: 14px; color: var(--text-light); margin-top: 4px; }}
  .positive {{ color: var(--green); }}
  .negative {{ color: var(--red); }}
  .neutral {{ color: var(--gray); }}
  .chart-container {{ position: relative; height: 400px; }}
  .chart-container-sm {{ position: relative; height: 350px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th {{ text-align: left; padding: 10px 12px; border-bottom: 2px solid var(--border); font-weight: 600; color: var(--text-light); text-transform: uppercase; font-size: 12px; letter-spacing: 0.05em; cursor: pointer; }}
  th:hover {{ color: var(--blue); }}
  td {{ padding: 10px 12px; border-bottom: 1px solid var(--border); }}
  tr:hover {{ background: #F3F4F6; }}
  .filter-bar {{ display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }}
  .filter-btn {{ padding: 6px 14px; border: 1px solid var(--border); border-radius: 20px; background: var(--card); cursor: pointer; font-size: 13px; transition: all 0.2s; }}
  .filter-btn:hover, .filter-btn.active {{ background: var(--blue); color: white; border-color: var(--blue); }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 12px; font-weight: 600; }}
  .badge-green {{ background: #D1FAE5; color: #065F46; }}
  .badge-red {{ background: #FEE2E2; color: #991B1B; }}
  .badge-gray {{ background: #F3F4F6; color: #374151; }}
  @media (max-width: 900px) {{
    .grid-2 {{ grid-template-columns: 1fr; }}
    .grid-4 {{ grid-template-columns: 1fr 1fr; }}
  }}
</style>
</head>
<body>
<div class="container">
  <h1>StreamRAG Benchmark Dashboard</h1>
  <p class="subtitle">Project: {project_dir} &middot; Generated: {now} &middot; {summary.test_count} tests</p>

  <!-- KPI Cards -->
  <div class="grid grid-4" style="margin-bottom: 24px;">
    <div class="card">
      <h3>Accuracy</h3>
      <div class="metric">{summary.avg_accuracy_with:.0%}</div>
      <div class="metric-sub {('positive' if summary.accuracy_delta_pp > 0 else 'negative' if summary.accuracy_delta_pp < 0 else 'neutral')}">{summary.accuracy_delta_pp:+.1f}pp vs baseline</div>
    </div>
    <div class="card">
      <h3>Time Saved</h3>
      <div class="metric">{abs(summary.time_saved_pct):.1f}%</div>
      <div class="metric-sub {('positive' if summary.time_saved_pct > 0 else 'negative' if summary.time_saved_pct < 0 else 'neutral')}">{'faster' if summary.time_saved_pct > 0 else 'slower'} ({summary.total_time_with:.0f}s vs {summary.total_time_without:.0f}s)</div>
    </div>
    <div class="card">
      <h3>Cost</h3>
      <div class="metric">${summary.total_cost_with:.2f}</div>
      <div class="metric-sub {('positive' if summary.cost_saved_pct > 0 else 'negative' if summary.cost_saved_pct < 0 else 'neutral')}">{abs(summary.cost_saved_pct):.1f}% {'saved' if summary.cost_saved_pct > 0 else 'more'} vs ${summary.total_cost_without:.2f}</div>
    </div>
    <div class="card">
      <h3>Perfect Tests</h3>
      <div class="metric">{summary.tests_at_100_with}/{summary.test_count}</div>
      <div class="metric-sub {('positive' if summary.tests_at_100_with >= summary.tests_at_100_without else 'negative')}">vs {summary.tests_at_100_without}/{summary.test_count} baseline</div>
    </div>
  </div>

  <!-- Charts Row 1 -->
  <div class="grid grid-2" style="margin-bottom: 24px;">
    <div class="card">
      <h3>Accuracy per Test</h3>
      <div class="chart-container"><canvas id="accuracyChart"></canvas></div>
    </div>
    <div class="card">
      <h3>Wall Time per Test</h3>
      <div class="chart-container"><canvas id="timeChart"></canvas></div>
    </div>
  </div>

  <!-- Charts Row 2 -->
  <div class="grid grid-2" style="margin-bottom: 24px;">
    <div class="card">
      <h3>Token Usage per Test</h3>
      <div class="chart-container"><canvas id="tokenChart"></canvas></div>
    </div>
    <div class="card">
      <h3>Cost per Test</h3>
      <div class="chart-container"><canvas id="costChart"></canvas></div>
    </div>
  </div>

  <!-- Detailed Table -->
  <div class="card" style="margin-bottom: 24px;">
    <h3>Detailed Results</h3>
    <div class="filter-bar" id="filterBar">
      <button class="filter-btn active" data-filter="all">All</button>
      <button class="filter-btn" data-filter="Dependency Analysis">Dependency</button>
      <button class="filter-btn" data-filter="Impact Analysis">Impact</button>
      <button class="filter-btn" data-filter="Architecture Tracing">Architecture</button>
      <button class="filter-btn" data-filter="Cross-Module Understanding">Cross-Module</button>
    </div>
    <table id="resultsTable">
      <thead>
        <tr>
          <th onclick="sortTable(0)">Test</th>
          <th onclick="sortTable(1)">Category</th>
          <th onclick="sortTable(2)">Accuracy (w/o)</th>
          <th onclick="sortTable(3)">Accuracy (w/)</th>
          <th onclick="sortTable(4)">Time (w/o)</th>
          <th onclick="sortTable(5)">Time (w/)</th>
          <th onclick="sortTable(6)">Tokens (w/o)</th>
          <th onclick="sortTable(7)">Tokens (w/)</th>
          <th onclick="sortTable(8)">Cost (w/o)</th>
          <th onclick="sortTable(9)">Cost (w/)</th>
        </tr>
      </thead>
      <tbody id="tableBody"></tbody>
    </table>
  </div>
</div>

<script>
const DATA = {data_json};

// Utility
function shortId(id) {{ return id.replace(/^\\d+_/, '').replace(/_/g, ' '); }}
function fmt(n, d=0) {{ return n.toLocaleString(undefined, {{maximumFractionDigits: d}}); }}
function accBadge(wo, wi) {{
  const diff = wi - wo;
  if (diff > 0.01) return '<span class="badge badge-green">+' + (diff*100).toFixed(0) + 'pp</span>';
  if (diff < -0.01) return '<span class="badge badge-red">' + (diff*100).toFixed(0) + 'pp</span>';
  return '<span class="badge badge-gray">same</span>';
}}

// Populate table
const tbody = document.getElementById('tableBody');
DATA.forEach(d => {{
  if (!d.without || !d.with_sr) return;
  const tr = document.createElement('tr');
  tr.dataset.category = d.category;
  tr.innerHTML = `
    <td>${{shortId(d.test_id)}}</td>
    <td>${{d.category}}</td>
    <td>${{(d.without.accuracy*100).toFixed(0)}}%</td>
    <td>${{(d.with_sr.accuracy*100).toFixed(0)}}% ${{accBadge(d.without.accuracy, d.with_sr.accuracy)}}</td>
    <td>${{d.without.time.toFixed(1)}}s</td>
    <td>${{d.with_sr.time.toFixed(1)}}s</td>
    <td>${{fmt(d.without.tokens)}}</td>
    <td>${{fmt(d.with_sr.tokens)}}</td>
    <td>$${{d.without.cost.toFixed(4)}}</td>
    <td>$${{d.with_sr.cost.toFixed(4)}}</td>
  `;
  tbody.appendChild(tr);
}});

// Filtering
document.querySelectorAll('.filter-btn').forEach(btn => {{
  btn.addEventListener('click', () => {{
    document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
    const filter = btn.dataset.filter;
    document.querySelectorAll('#tableBody tr').forEach(tr => {{
      tr.style.display = (filter === 'all' || tr.dataset.category === filter) ? '' : 'none';
    }});
  }});
}});

// Sorting
let sortDir = {{}};
function sortTable(col) {{
  const rows = Array.from(tbody.querySelectorAll('tr'));
  sortDir[col] = !sortDir[col];
  rows.sort((a, b) => {{
    let va = a.cells[col].textContent.replace(/[^\\d.-]/g, '');
    let vb = b.cells[col].textContent.replace(/[^\\d.-]/g, '');
    const na = parseFloat(va), nb = parseFloat(vb);
    if (!isNaN(na) && !isNaN(nb)) return sortDir[col] ? na - nb : nb - na;
    return sortDir[col] ? va.localeCompare(vb) : vb.localeCompare(va);
  }});
  rows.forEach(r => tbody.appendChild(r));
}}

// Charts
const labels = DATA.map(d => shortId(d.test_id));
const wo_acc = DATA.map(d => d.without ? d.without.accuracy * 100 : 0);
const wi_acc = DATA.map(d => d.with_sr ? d.with_sr.accuracy * 100 : 0);
const wo_time = DATA.map(d => d.without ? d.without.time : 0);
const wi_time = DATA.map(d => d.with_sr ? d.with_sr.time : 0);
const wo_tok = DATA.map(d => d.without ? d.without.tokens / 1000 : 0);
const wi_tok = DATA.map(d => d.with_sr ? d.with_sr.tokens / 1000 : 0);
const wo_cost = DATA.map(d => d.without ? d.without.cost : 0);
const wi_cost = DATA.map(d => d.with_sr ? d.with_sr.cost : 0);

const chartOpts = {{
  responsive: true, maintainAspectRatio: false,
  plugins: {{ legend: {{ position: 'top' }} }},
}};

new Chart(document.getElementById('accuracyChart'), {{
  type: 'bar',
  data: {{
    labels,
    datasets: [
      {{ label: 'Without StreamRAG', data: wo_acc, backgroundColor: '#6B7280' }},
      {{ label: 'With StreamRAG', data: wi_acc, backgroundColor: '#2563EB' }},
    ]
  }},
  options: {{ ...chartOpts, scales: {{ y: {{ beginAtZero: true, max: 105, title: {{ display: true, text: 'Accuracy (%)' }} }} }} }}
}});

new Chart(document.getElementById('timeChart'), {{
  type: 'bar',
  data: {{
    labels,
    datasets: [
      {{ label: 'Without StreamRAG', data: wo_time, backgroundColor: '#6B7280' }},
      {{ label: 'With StreamRAG', data: wi_time, backgroundColor: '#2563EB' }},
    ]
  }},
  options: {{ ...chartOpts, scales: {{ y: {{ beginAtZero: true, title: {{ display: true, text: 'Seconds' }} }} }} }}
}});

new Chart(document.getElementById('tokenChart'), {{
  type: 'bar',
  data: {{
    labels,
    datasets: [
      {{ label: 'Without StreamRAG', data: wo_tok, backgroundColor: '#6B7280' }},
      {{ label: 'With StreamRAG', data: wi_tok, backgroundColor: '#2563EB' }},
    ]
  }},
  options: {{ ...chartOpts, scales: {{ y: {{ beginAtZero: true, title: {{ display: true, text: 'Tokens (thousands)' }} }} }} }}
}});

new Chart(document.getElementById('costChart'), {{
  type: 'bar',
  data: {{
    labels,
    datasets: [
      {{ label: 'Without StreamRAG', data: wo_cost, backgroundColor: '#6B7280' }},
      {{ label: 'With StreamRAG', data: wi_cost, backgroundColor: '#2563EB' }},
    ]
  }},
  options: {{ ...chartOpts, scales: {{ y: {{ beginAtZero: true, title: {{ display: true, text: 'Cost (USD)' }} }} }} }}
}});
</script>
</body>
</html>"""

    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    with open(output_path, "w") as f:
        f.write(html)

    return output_path

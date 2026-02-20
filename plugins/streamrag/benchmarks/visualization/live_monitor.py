"""Live monitoring HTML page for benchmark runs.

Generates a self-refreshing HTML page that updates as each test completes.
The benchmark runner calls update() after each test to write new results.
"""

import json
import os
from datetime import datetime
from typing import Dict, List, Optional


class LiveMonitor:
    """Manages a live-updating HTML page during benchmark execution."""

    def __init__(self, output_path: str, total_steps: int, project_dir: str = ""):
        self.output_path = output_path
        self.total_steps = total_steps
        self.project_dir = project_dir
        self.completed: List[Dict] = []
        self.start_time = datetime.now()
        self._write_html()

    def update(self, step: int, test_id: str, mode: str, wall_time: float,
               accuracy: float, tokens: int, cost: float, turns: int,
               error: str = ""):
        """Record a completed test step and update the HTML."""
        self.completed.append({
            "step": step,
            "test_id": test_id,
            "mode": mode,
            "wall_time": wall_time,
            "accuracy": accuracy,
            "tokens": tokens,
            "cost": cost,
            "turns": turns,
            "error": error,
            "timestamp": datetime.now().isoformat(),
        })
        self._write_html()

    def finish(self):
        """Mark the benchmark as complete (stops auto-refresh)."""
        self._write_html(finished=True)

    def _write_html(self, finished: bool = False):
        """Write the current state to the HTML file."""
        pct = len(self.completed) / max(self.total_steps, 1) * 100
        elapsed = (datetime.now() - self.start_time).total_seconds()
        now = datetime.now().strftime("%H:%M:%S")

        # Estimate remaining time
        if self.completed:
            avg_per_step = elapsed / len(self.completed)
            remaining = avg_per_step * (self.total_steps - len(self.completed))
            eta = f"{remaining / 60:.0f}m {remaining % 60:.0f}s"
        else:
            eta = "calculating..."

        rows_html = ""
        for r in reversed(self.completed):
            tag = "WITH" if "with" in r["mode"] else "W/O"
            status_class = "error" if r["error"] else ("good" if r["accuracy"] >= 0.8 else "warn")
            rows_html += f"""<tr class="{status_class}">
                <td>{r['step']}/{self.total_steps}</td>
                <td>{r['test_id']}</td>
                <td><span class="tag {'tag-with' if 'with' in r['mode'] else 'tag-without'}">{tag}</span></td>
                <td>{r['wall_time']:.1f}s</td>
                <td>{r['accuracy']:.0%}</td>
                <td>{r['tokens']:,}</td>
                <td>${r['cost']:.4f}</td>
                <td>{r['turns']}</td>
                <td>{r['error'] or 'OK'}</td>
            </tr>"""

        refresh_meta = "" if finished else '<meta http-equiv="refresh" content="5">'
        status_text = "COMPLETE" if finished else "RUNNING"
        status_color = "#10B981" if finished else "#F59E0B"

        html = f"""<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
{refresh_meta}
<title>StreamRAG Benchmark - Live</title>
<style>
  body {{ font-family: -apple-system, sans-serif; background: #111827; color: #F9FAFB; margin: 0; padding: 24px; }}
  h1 {{ font-size: 24px; margin-bottom: 4px; }}
  .meta {{ color: #9CA3AF; font-size: 14px; margin-bottom: 20px; }}
  .progress-bar {{ background: #1F2937; border-radius: 8px; height: 32px; overflow: hidden; margin-bottom: 20px; position: relative; }}
  .progress-fill {{ background: linear-gradient(90deg, #2563EB, #3B82F6); height: 100%; transition: width 0.5s; border-radius: 8px; }}
  .progress-text {{ position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%); font-weight: 600; font-size: 14px; }}
  .stats {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; margin-bottom: 20px; }}
  .stat {{ background: #1F2937; padding: 16px; border-radius: 8px; text-align: center; }}
  .stat-value {{ font-size: 28px; font-weight: 700; }}
  .stat-label {{ font-size: 12px; color: #9CA3AF; text-transform: uppercase; margin-top: 4px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th {{ text-align: left; padding: 8px 12px; border-bottom: 2px solid #374151; color: #9CA3AF; font-size: 12px; text-transform: uppercase; }}
  td {{ padding: 8px 12px; border-bottom: 1px solid #1F2937; }}
  tr.good td:nth-child(5) {{ color: #10B981; }}
  tr.warn td:nth-child(5) {{ color: #F59E0B; }}
  tr.error td:nth-child(9) {{ color: #EF4444; }}
  .tag {{ padding: 2px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; }}
  .tag-with {{ background: #1E3A5F; color: #60A5FA; }}
  .tag-without {{ background: #374151; color: #9CA3AF; }}
  .status {{ display: inline-block; padding: 4px 12px; border-radius: 20px; font-weight: 600; font-size: 13px; background: {status_color}22; color: {status_color}; }}
</style>
</head><body>
<h1>StreamRAG Benchmark <span class="status">{status_text}</span></h1>
<p class="meta">Project: {self.project_dir} &middot; Updated: {now} &middot; ETA: {eta if not finished else 'done'}</p>

<div class="progress-bar">
  <div class="progress-fill" style="width: {pct:.0f}%"></div>
  <div class="progress-text">{len(self.completed)}/{self.total_steps} ({pct:.0f}%)</div>
</div>

<div class="stats">
  <div class="stat"><div class="stat-value">{len(self.completed)}</div><div class="stat-label">Completed</div></div>
  <div class="stat"><div class="stat-value">{self.total_steps - len(self.completed)}</div><div class="stat-label">Remaining</div></div>
  <div class="stat"><div class="stat-value">{elapsed:.0f}s</div><div class="stat-label">Elapsed</div></div>
  <div class="stat"><div class="stat-value">${sum(r['cost'] for r in self.completed):.2f}</div><div class="stat-label">Cost So Far</div></div>
</div>

<table>
  <thead><tr>
    <th>Step</th><th>Test</th><th>Mode</th><th>Time</th><th>Accuracy</th><th>Tokens</th><th>Cost</th><th>Turns</th><th>Status</th>
  </tr></thead>
  <tbody>{rows_html}</tbody>
</table>
</body></html>"""

        os.makedirs(os.path.dirname(self.output_path), exist_ok=True)
        with open(self.output_path, "w") as f:
            f.write(html)

(function () {
  'use strict';

  var node = document.getElementById('stats-chart-data');
  if (!node || typeof Chart === 'undefined') return;

  var data;
  try {
    data = JSON.parse(node.textContent);
  } catch (err) {
    return;
  }

  var root = document.documentElement;
  var drawn = [];

  function rgbVar(name, fallback) {
    var value = getComputedStyle(root).getPropertyValue(name).trim();
    if (!value) return fallback;
    return 'rgb(' + value.split(/\s+/).join(', ') + ')';
  }

  function ink() { return rgbVar('--c-ink', '#0f172a'); }
  function grid() { return rgbVar('--c-border', '#e2e8f0'); }
  function surface() { return rgbVar('--c-surface', '#ffffff'); }
  function accent() { return rgbVar('--c-primary', '#4f46e5'); }

  function reduced() {
    return root.getAttribute('data-reduce-motion') === '1' ||
      !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  }

  function formatValue(unit, value) {
    if (value == null || value !== value) return '-';
    if (unit === '%') return value + '%';
    return unit ? value + ' ' + unit : String(value);
  }

  function fills(series) {
    var count = series.values.length;
    var colors = series.colors || [];
    var out = [];
    var i;
    for (i = 0; i < count; i += 1) {
      if (series.accent || !colors.length) out.push(accent());
      else if (colors.length === 1) out.push(colors[0]);
      else out.push(colors[i] || accent());
    }
    return out;
  }

  function pointValue(item, kind, horizontal) {
    if (kind === 'doughnut') return item.parsed;
    return horizontal ? item.parsed.x : item.parsed.y;
  }

  function mount(series) {
    if (!series || !series.labels || !series.labels.length) return;
    var canvas = document.querySelector('[data-chart="' + series.id + '"]');
    if (!canvas) return;
    var sum = series.values.reduce(function (total, value) { return total + value; }, 0);
    var kind = series.id === 'orders' && sum > 0 ? 'doughnut' : 'bar';
    var horizontal = series.id === 'progress';
    var box = canvas.parentElement;
    if (horizontal) box.style.height = Math.max(192, series.labels.length * 40 + 28) + 'px';

    var valueScale = {
      beginAtZero: true,
      max: series.max == null ? undefined : series.max,
      grid: { color: grid() },
      ticks: { color: ink(), precision: 0 }
    };
    var labelScale = {
      grid: { display: false },
      ticks: {
        color: ink(),
        autoSkip: false,
        callback: function (value) {
          var label = this.getLabelForValue(value);
          label = label == null ? '' : String(label);
          return label.length > 18 ? label.slice(0, 17) + '\u2026' : label;
        }
      }
    };

    var chart = new Chart(canvas, {
      type: kind,
      data: {
        labels: series.labels.slice(),
        datasets: [{
          data: series.values.slice(),
          backgroundColor: fills(series),
          borderColor: kind === 'doughnut' ? surface() : 'transparent',
          borderWidth: kind === 'doughnut' ? 2 : 0,
          borderRadius: kind === 'bar' ? 6 : 0,
          maxBarThickness: horizontal ? 18 : 36,
          hoverOffset: 6
        }]
      },
      options: {
        indexAxis: horizontal ? 'y' : 'x',
        responsive: true,
        maintainAspectRatio: false,
        animation: reduced() ? false : { duration: 240 },
        color: ink(),
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: function (item) {
                return item.label + ': ' + formatValue(series.unit, pointValue(item, kind, horizontal));
              }
            }
          }
        },
        scales: kind === 'doughnut' ? {} : {
          x: horizontal ? valueScale : labelScale,
          y: horizontal ? labelScale : valueScale
        }
      }
    });

    var hidden = {};
    var original = series.values.slice();
    document.querySelectorAll('[data-chart-key="' + series.id + '"]').forEach(function (btn) {
      var index = Number(btn.getAttribute('data-index'));
      function showTip() {
        var meta = chart.getDatasetMeta(0);
        var el = meta.data[index];
        if (!el || hidden[index]) return;
        var active = [{ datasetIndex: 0, index: index }];
        chart.setActiveElements(active);
        if (chart.tooltip) chart.tooltip.setActiveElements(active, { x: el.x, y: el.y });
        chart.update('none');
      }
      btn.addEventListener('focus', showTip);
      btn.addEventListener('mouseenter', showTip);
      btn.addEventListener('click', function () {
        hidden[index] = !hidden[index];
        btn.setAttribute('aria-pressed', hidden[index] ? 'false' : 'true');
        chart.data.datasets[0].data = original.map(function (value, i) {
          return hidden[i] ? null : value;
        });
        chart.update();
      });
    });

    drawn.push({ chart: chart, series: series, kind: kind });
  }

  function restyle() {
    drawn.forEach(function (item) {
      var chart = item.chart;
      var color = ink();
      chart.options.color = color;
      ['x', 'y'].forEach(function (axis) {
        var scale = chart.options.scales && chart.options.scales[axis];
        if (!scale || !scale.ticks) return;
        scale.ticks.color = color;
        if (scale.grid) scale.grid.color = grid();
      });
      var dataset = chart.data.datasets[0];
      dataset.backgroundColor = fills(item.series);
      if (item.kind === 'doughnut') dataset.borderColor = surface();
      chart.update('none');
    });
  }

  ['progress', 'orders', 'forum', 'modules'].forEach(function (key) { mount(data[key]); });

  if (window.MutationObserver) {
    new MutationObserver(restyle).observe(root, {
      attributes: true,
      attributeFilter: ['class', 'data-theme', 'data-contrast', 'data-reduce-motion']
    });
  }
})();

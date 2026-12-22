
{
  const total = raw.load.gpu.seconds;
  let rows, metric = 0;
  const panel = $('#pressure');
  const slider = $('#moment');
  const metrics = [
    ['client_cpu', 'Desktop CPU · %', '%'],
    ['pss', 'Desktop memory · MiB', ' MiB'],
    ['owners', 'PTY trees · MiB', ' MiB'],
    ['latency', 'Slower screen check · ms', ' ms'],
  ];
  let series, ymax;
  const canvas = $('#plot');
  const pens = ['#53e897','#85bfff','#ffca80'];
  function draw() {
    const width = Math.floor(canvas.getBoundingClientRect().width), height = 222;
    if (!width) return;
    const dx = i => 47 + i * (width - 62) / (total - 1);
    const dy = n => height - 25 - (height - 44) * n / ymax;
    const ratio = window.devicePixelRatio;
    canvas.width = Math.ceil(width * ratio);
    canvas.height = Math.ceil(height * ratio);
    const ctx = canvas.getContext('2d');
    ctx.scale(ratio, ratio);
    ctx.font = '11px CommitMono, monospace';
    ctx.textAlign = 'right';
    ctx.fillStyle = '#b3bfb9';
    for (let i=0;i<=4;i++) {
      const value = i*ymax/4, y=dy(value);
      ctx.fillText(String(+value.toFixed(1)),39,y+4);
      ctx.fillStyle = '#273a32';
      ctx.fillRect(dx(0),y,width-60,1);
      ctx.fillStyle = '#b3bfb9';
    }
    ctx.textAlign = 'center';
    for (let i=0;i<total;i++) if (i===0 || (i+1)%5===0) ctx.fillText(`${i+1}s`,dx(i),height-3);
    const index = +slider.value - 1;
    ctx.fillRect(dx(index),dy(ymax),1,dy(0)-dy(ymax));
    series.forEach((samples,n) => {
      ctx.beginPath();
      ctx.strokeStyle = pens[n];
      ctx.setLineDash([[],[7,3],[2,3]][n]);
      ctx.lineWidth = 2;
      samples.forEach((v,i) => ctx.lineTo(dx(i),dy(v)));
      ctx.stroke();
      ctx.beginPath();
      ctx.fillStyle = pens[n];
      ctx.arc(dx(index),dy(samples[index]),4,0,Math.PI*2);
      ctx.fill();
    });
  }
  function show() {
    const index = +slider.value - 1;
    $('#instant').textContent = `Sample ${index+1} / ${total}`;
    all('#pressure .trace-values b').forEach((el,n) => el.textContent = series[n][index] + panel.dataset.unit);
    draw();
  }
  function select(index) {
    const [key,title,unit] = metrics[index];
    panel.dataset.unit = unit;
    metric = index;
    all('#pressure .measures button').forEach((b,i) => b.setAttribute('aria-pressed', i===index));
    series = rows.map(r => r.samples.map((s,i) => key==='latency' ? Math.max(r.keys_ms[2*i][1],r.keys_ms[2*i+1][1]) : s[key]));
    ymax = Math.max(4,Math.ceil(Math.max(...series.flat())/4)*4);
    $('#axis').textContent = title;
    show();
  }
  function backend(index) {
    all('#pressure .environments button').forEach((b,i) => b.setAttribute('aria-pressed', i===index));
    $('#trace-environment').textContent = index ? 'Xvfb · 30 samples' : 'XWayland · 30 samples';
    rows = (index ? raw.load.xvfb : raw.load.gpu).clients;
    select(metric);
  }
  all('#pressure .environments button').forEach((b,i) => b.onclick = () => backend(i));
  all('#pressure .measures button').forEach((b,i) => b.onclick = () => select(i));
  slider.oninput=show;
  canvas.onclick = e => {
    slider.value = 1 + Math.round((e.offsetX-47)/(canvas.clientWidth-62)*(total-1));
    show();
  };
  backend(0);
  new ResizeObserver(draw).observe(canvas);
  document.fonts.ready.then(draw);
}

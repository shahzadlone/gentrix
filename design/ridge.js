// Original, deterministic landscape for the sample website. No remote assets.
function paintRidge(canvas, scene) {
  const w = 1200,
    h = 880;
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  let seed = 11078 + scene * 173;
  const random = () => (seed = (Math.imul(1664525, seed) + 1013904223) >>> 0) / 4294967296;
  const sky = [
    ['#373579', '#9764b2', '#ea8f94', '#ffb97f', '#ffdb96'],
    ['#162658', '#4959aa', '#ab8ecc', '#eda2ae', '#ffc794'],
    ['#063d59', '#217b94', '#98ced1', '#efb89d', '#f6dfbb'],
  ][scene];
  function gradient(top, bottom, colors) {
    const g = ctx.createLinearGradient(0, top, 0, bottom);
    colors.forEach((c, i) => g.addColorStop(i / (colors.length - 1), c));
    return g;
  }
  function polygon(points, fill) {
    ctx.beginPath();
    for (const [x, y] of points) ctx.lineTo(x, y);
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
  }
  ctx.fillStyle = gradient(0, 588, sky);
  ctx.fillRect(0, 0, w, h);
  for (let i = 0; i < 200; i++) {
    ctx.fillStyle = `rgba(255,255,242,${random() * 0.75})`;
    const r = random() * 2.3;
    ctx.fillRect(random() * w, random() * 230, r, r);
  }
  const sx = [773, 510, 740][scene],
    sy = [250, 177, 170][scene];
  const glow = ctx.createRadialGradient(sx, sy, 48, sx, sy, 380);
  glow.addColorStop(0, '#ffdf9780');
  glow.addColorStop(1, '#ffad6900');
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, w, h);
  ctx.beginPath();
  ctx.arc(sx, sy, 75, 0, Math.PI * 2);
  ctx.fillStyle = '#fff1c6';
  ctx.fill();
  for (let i = 0; i < 32; i++) {
    const x = random() * w - 150,
      y = 120 + random() * 300;
    polygon(
      [
        [x, y],
        [x + 80, y - random() * 8],
        [x + 300 * random() + 100, y],
        [x + 95, y + random() * 5],
      ],
      `rgba(255,217,182,${0.05 + random() * 0.2})`,
    );
  }
  // A midpoint-displaced ridgeline keeps the silhouette detailed at large sizes.
  function ridge(a, b, d, out) {
    if (b[0] - a[0] < 3) {
      out.push(a);
      return;
    }
    const mid = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + (random() - 0.5) * d];
    ridge(a, mid, d * 0.61, out);
    ridge(mid, b, d * 0.61, out);
  }
  function layer(anchors, roughness, fill) {
    const edge = [];
    for (let i = 1; i < anchors.length; i++) ridge(anchors[i - 1], anchors[i], roughness, edge);
    edge.push(anchors.at(-1));
    polygon([...edge, [w, h], [0, h]], fill);
    return edge;
  }
  layer(
    [
      [0, 305],
      [270, 450],
      [630, 390],
      [845, 463],
      [1200, 334],
    ],
    95,
    '#cd7895',
  );
  const peaks = [
    [0, 435],
    [134, 323],
    [238, 375],
    [437, 212 + scene * 52],
    [508, 274],
    [561, 259 + scene * 47],
    [715, 416],
    [923, 496],
    [1132, 355],
    [1200, 399],
  ];
  const edge = layer(peaks, 54, gradient(210, 600, ['#553e7d', '#885687', '#ba7393']));
  ctx.save();
  ctx.clip();
  for (let i = 1; i < edge.length - 12; i += 5) {
    const [x, y] = edge[i],
      [nx, ny] = edge[i + 12],
      depth = 25 + random() * 160;
    const lit = ny > y;
    polygon(
      [
        [x, y - 4],
        [nx, ny - 5],
        [nx + random() * 40 - 20, ny + depth * 0.45],
        [x - depth * 0.29, y + depth],
        [x + 12, y + depth * 0.34],
      ],
      lit ? '#ffcca447' : '#32276340',
    );
    if (y < 336)
      polygon(
        [
          [x, y - 6],
          [nx, ny - 5],
          [x + 12, y + random() * 70 + 9],
        ],
        lit ? '#ffebcfba' : '#d1b0d169',
      );
  }
  ctx.restore();
  layer(
    [
      [0, 392],
      [160, 420],
      [384, 515],
      [573, 468],
      [691, 527],
      [988, 416],
      [1200, 366],
    ],
    52,
    gradient(375, 618, ['#6c467e', '#9a5b87']),
  );
  layer(
    [
      [0, 446],
      [268, 485],
      [431, 555],
      [638, 601],
      [868, 478],
      [944, 464],
      [1200, 414],
    ],
    29,
    gradient(410, 680, ['#403367', '#775180']),
  );
  const forest = (anchors, fill, size) => {
    const points = layer(anchors, 26, fill);
    for (const [x, y] of points) {
      const height = (0.1 + random() ** 2) * size * (0.42 + Math.abs(x - 640) / 600);
      polygon(
        [
          [x - height * 0.14, y + 4],
          [x - height * 0.05, y - height * 0.5],
          [x - height * 0.1, y - height * 0.44],
          [x, y - height],
          [x + height * 0.11, y - height * 0.37],
          [x + height * 0.06, y - height * 0.41],
          [x + height * 0.16, y + 6],
        ],
        fill,
      );
    }
  };
  forest(
    [
      [0, 465],
      [255, 577],
      [496, 594],
      [617, 650],
      [813, 589],
      [1200, 505],
    ],
    '#372e5c',
    23,
  );
  forest(
    [
      [0, 547],
      [286, 664],
      [670, 713],
      [926, 642],
      [1200, 551],
    ],
    '#252343',
    51,
  );
  forest(
    [
      [0, 634],
      [230, 707],
      [526, 807],
      [798, 734],
      [1200, 591],
    ],
    '#14182e',
    91,
  );
  const image = ctx.getImageData(0, 0, w, h),
    data = image.data;
  for (let i = 0; i < data.length; i += 4) {
    const grain = (random() - 0.5) * 16;
    data[i] += grain;
    data[i + 1] += grain;
    data[i + 2] += grain;
  }
  ctx.putImageData(image, 0, 0);
}

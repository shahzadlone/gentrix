// Explicit sRGB swatches make a bookmarked theme reproducible. Do not recolor the website preview.
const palettes = {
  // Bookmark key: [base, panel, accent, secondary, description, optional Vim gallery label].
  Source: ['#0b0b0b', '#141414', '#06b250', '#39e265', 'Brand green on obsidian. Single-color actions and flat outlines.'],
  Iris: ['#0c0c16', '#171725', '#b8a5ff', '#73e7e1', 'A violet focus ring keeps cyan links separate from actions.'],
  Tide: ['#071617', '#102425', '#72e5ce', '#9bbfff', 'Cool, low-chroma surfaces with mint focus and sky links.'],
  Ember: ['#171013', '#25191c', '#ffab80', '#ff8cba', 'Warm plum surfaces and apricot controls with rose details.'],
  Signal: ['#090c0c', '#101515', '#baf578', '#70d6fa', 'A high-luminance lime pointer on neutral graphite.'],
  Orbit: ['#070f1c', '#111d2e', '#7fbaff', '#bba1ff', 'Adjacent blues and violets keep the workspace cool.'],
  Orchid: ['#170e1e', '#24162d', '#eea4ff', '#ffc5a2', 'A warm peach counterpoint to a rich purple hierarchy.'],
  Saffron: ['#15120d', '#211e18', '#ffce68', '#a3cfef', 'Amber controls and cool steel links on a brown-black field.'],
  Glacier: ['#081721', '#112430', '#6fe3ff', '#bad2ff', 'A cyan focus edge against slate blue.'],
  Oxide: ['#180d0f', '#251719', '#ff9097', '#ffc091', 'Coral and copper over a muted red ground.'],
  Fern: ['#0c1511', '#15231a', '#92dea5', '#d5db93', 'Analogous greens and soft olive on pine.'],
  Carbon: ['#101112', '#1c1d1e', '#ededed', '#bcc7d4', 'Near-neutral chrome leaves more color for status and code.'],
  Bloom: ['#150f18', '#251a26', '#ff9fce', '#9be4db', 'Rose and sea glass balance a dusky purple surface.'],
  Marine: ['#101329', '#191f38', '#a2adff', '#6de8c6', 'Periwinkle controls against deep ultramarine.'],
  Sand: ['#181614', '#25211e', '#f3d1aa', '#a3d9cf', 'A low-chroma alternative to bright terminal accents.'],
  Eclipse: ['#000000', '#080808', '#ffffff', '#eeeeee', 'Maximum black and white separation on the base surface.'],
  Clay: ['#eeeae2', '#fcfaf5', '#a03a1c', '#276658', 'Rust leads on warm paper; pine links sit behind it.'],
  Delft: ['#e8edf5', '#fafbff', '#244cc2', '#7844a2', 'Cool white and cobalt, with a restrained plum secondary.'],
  Lotus: ['#f1e7ed', '#fffbfd', '#98225d', '#6b4596', 'Pink-tinted paper with berry ink.'],
  Willow: ['#e6efe8', '#f9fdf9', '#006139', '#345a68', 'Pale green and deep evergreen against blue-gray.'],
  Linen: ['#efece3', '#fffdf6', '#644820', '#364f77', 'Cream ground with brown ink and navy links.'],
  Quartz: ['#ece9f6', '#fcfaff', '#6435a7', '#155d75', 'Light lavender and deep violet, anchored by teal.'],
  Mist: ['#e2f0f0', '#f8fdfc', '#006069', '#54459a', 'A cool ocean tint with petrol blue controls.'],
  Chalk: ['#ececec', '#ffffff', '#151515', '#404040', 'Neutral, print-like surfaces with black focus.'],

  // Four-color workspace adaptations, not syntax themes. Keep keys URL-safe and dash-free.
  Desert: ['#333333', '#3c3c3c', '#89fb98', '#ffa0a0', 'Vim’s desert pairs mint identifiers with salmon constants on gray.', 'Desert'],
  Gruvbox: ['#282828', '#32302f', '#fabd2f', '#8ec07c', 'Bright yellow and grassy aqua on Gruvbox’s warm charcoal.', 'Gruvbox'],
  Solarized: ['#002b36', '#073642', '#2aa198', '#b58900', 'Solarized Dark puts cyan and ochre on a deep blue-green field.', 'Solarized'],
  Dracula: ['#21222c', '#282a36', '#ff79c6', '#50fa7b', 'Electric pink and bright green stand out against blue-gray.', 'Dracula'],
  Nord: ['#2e3440', '#3b4252', '#88c0d0', '#ebcb8b', 'Frost blue and pale gold lift Nord’s slate surfaces.', 'Nord'],
  Kanagawa: ['#1f1f28', '#2a2a37', '#7fb4ca', '#98bb6c', 'Wave’s sumi ink with spring blue and spring green.', 'Kanagawa'],
  TokyoNight: ['#1f2335', '#24283b', '#7aa2f7', '#f7768e', 'Storm’s blue focus and coral highlights on indigo.', 'Tokyo Night'],
  Peachpuff: ['#f5c195', '#ffdab9', '#c00058', '#406090', 'Vim’s peach paper, raspberry constants and blue comments.', 'Peachpuff'],
  Catppuccin: ['#e6e9ef', '#eff1f5', '#8839ef', '#d20f39', 'Latte’s cool porcelain surfaces with mauve and red.', 'Catppuccin'],
  RosePine: ['#faf4ed', '#fffaf3', '#286983', '#b4637a', 'Dawn’s warm ivory paper, pine blue and dusty rose.', 'Rosé Pine'],
};

function luminance(hex) {
  const channels = hex.slice(1).match(/../g).map((pair) => {
    const value = parseInt(pair, 16) / 255;
    return value <= .04045 ? value / 12.92 : ((value + .055) / 1.055) ** 2.4;
  });
  return .2126 * channels[0] + .7152 * channels[1] + .0722 * channels[2];
}
function contrast(a, b) {
  const x = luminance(a), y = luminance(b);
  return (Math.max(x, y) + .05) / (Math.min(x, y) + .05);
}
for (const [name, [base, panel, accent, secondary, note, vim]] of Object.entries(palettes)) {
  const light = luminance(panel) > .5;
  palettes[name] = { base, panel, accent, secondary, note, light, vim, label: vim || name };
}

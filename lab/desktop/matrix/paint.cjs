// capturePage races surface replacement on a resize. The offscreen paint event
// delivers the actual compositor output; reject old sizes still in flight.
module.exports = async function paint(page, width) {
  await page.executeJavaScript('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))');
  return new Promise((resolve,reject) => {
    const release = () => { clearTimeout(deadline); page.removeListener('paint', onPaint); };
    function onPaint(_event, _dirty, image) {
      const size = image.getSize();
      if (size.width !== width || size.height !== 448) return;
      release();
      resolve(image.toBitmap());
    }
    const deadline = setTimeout(() => {release(); reject(Error(`No ${width}px guest paint`));},6000);
    page.on('paint',onPaint);
    page.invalidate();
  });
};
